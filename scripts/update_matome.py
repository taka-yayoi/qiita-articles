#!/usr/bin/env python3
"""
まとめ記事の自動更新スクリプト

分類はこのスクリプトでは行わない。記事をどの見出しに入れるかは
matome/assignments.json (記事ID → ページと見出し) に書かれており、
このスクリプトはその内容のとおりに4つのまとめページを直す。

処理内容:
1. Qiita APIから記事の統計を取得する
2. matome/config.json にある見出しがページになければ作る
3. matome/assignments.json のとおりに記事の行を追加・移動・削除する
4. 冒頭の「定期的に更新しているページ」の枠を書き出す
5. 冒頭の「名称が変わった製品・機能」の表と、見出しごとの説明文を書き出す
6. 人気マーカーを更新する
"""
import os
import re
import json
import requests
from datetime import date, datetime, timedelta, timezone

# Configuration
QIITA_USER = "taka_yayoi"
PUBLIC_DIR = "public"
MATOME_DIR = "matome"
ASSIGNMENTS_FILE = os.path.join(MATOME_DIR, "assignments.json")
CONFIG_FILE = os.path.join(MATOME_DIR, "config.json")
NOTES_FILE = os.path.join(MATOME_DIR, "notes.json")
SEMINAR_EVENTS_FILE = os.path.join(MATOME_DIR, "seminar_events.json")
# セミナー・ハンズオンまとめページ
SEMINAR_FILE = "68452723299f90d3c3b8.md"
SEMINAR_UPCOMING_HEADING = "# 開催予定"
SEMINAR_PAST_HEADING = "# 開催済み"
SEMINAR_ENTRY_PATTERN = re.compile(r"^- \*\*(\d{4})/(\d{1,2})/(\d{1,2})")
# 注記を入れて内容が変わった記事のファイル名を書き出す先（ワークフローが公開に使う）
CHANGED_ARTICLES_FILE = os.environ.get("CHANGED_ARTICLES_FILE", "/tmp/changed_articles.txt")

# まとめ記事の定義
MATOME_FILES = {
    "matome1": "c6907e2b861cb1070f4d.md",  # イベント、チュートリアル等
    "matome2": "68fc3d67880d2dcb32bb.md",  # Spark, Delta Lake, Unity Catalog等
    "matome3": "6a39a3fc5d24780b09a0.md",  # 機械学習、生成AI/LLM
    "matome4": "51498e315d95692b243a.md",  # AIエージェント、MLflow、Apps等
}

# 除外するID（まとめ記事自体、リリースノート等）
EXCLUDE_IDS = set([
    "c6907e2b861cb1070f4d",  # まとめ1
    "68fc3d67880d2dcb32bb",  # まとめ2
    "6a39a3fc5d24780b09a0",  # まとめ3
    "51498e315d95692b243a",  # まとめ4
    "57923e2d159a65a22118",  # リリースノート
    "68452723299f90d3c3b8",  # セミナーまとめ
    "2af61d3fa992a589ec26",  # 自動生成まとめ
])

# 人気マーカーの閾値
FIRE_THRESHOLD_LIKES = 20
FIRE_THRESHOLD_VIEWS = 10000
STAR_THRESHOLD_LIKES = 10
STAR_THRESHOLD_VIEWS = 5000

# 未分類の記事として報告する範囲（日数）
UNASSIGNED_WINDOW_DAYS = 120

QUICK_LINKS_TITLE = "**定期的に更新しているページ**"
TERMS_SUMMARY = "<details><summary>名称が変わった製品・機能</summary>"
HEADING_PATTERN = re.compile(r"^#{1,3} ")
ENTRY_DATE_PATTERN = re.compile(r"^- \[(\d{4}-\d{2}-\d{2})\]")
ENTRY_ID_PATTERN = re.compile(r"https://qiita\.com/taka_yayoi/items/([a-f0-9]+)\)")


def fetch_article_stats():
    """Qiita APIから記事統計を取得"""
    token = os.environ.get("QIITA_TOKEN")
    if not token:
        print("Warning: QIITA_TOKEN not set, skipping stats fetch")
        return {}

    headers = {"Authorization": f"Bearer {token}"}
    stats = {}
    page = 1

    print("Fetching article stats from Qiita API...")
    while True:
        url = f"https://qiita.com/api/v2/users/{QIITA_USER}/items?page={page}&per_page=100"
        response = requests.get(url, headers=headers)
        if response.status_code != 200:
            print(f"API error: {response.status_code}")
            break

        articles = response.json()
        if not articles:
            break

        for article in articles:
            stats[article["id"]] = {
                "title": article["title"],
                "likes_count": article["likes_count"],
                "page_views_count": article.get("page_views_count", 0),
                "created_at": article["created_at"],
                "tags": [tag["name"] for tag in article["tags"]],
            }

        page += 1

    print(f"Fetched stats for {len(stats)} articles")

    # Save stats to file
    with open("article_stats.json", "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)

    return stats


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_pages():
    """4つのまとめページを行のリストとして読み込む"""
    pages = {}
    for key, filename in MATOME_FILES.items():
        filepath = os.path.join(PUBLIC_DIR, filename)
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                pages[key] = f.read().split("\n")
    return pages


def save_pages(pages):
    for key, lines in pages.items():
        filepath = os.path.join(PUBLIC_DIR, MATOME_FILES[key])
        with open(filepath, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))


def find_heading(lines, heading):
    """見出しの行番号を返す（行全体が一致するものだけ）"""
    for i, line in enumerate(lines):
        if line.strip() == heading:
            return i
    return None


def section_end(lines, start):
    """見出しの次の見出し（レベルを問わない）の行番号を返す"""
    for i in range(start + 1, len(lines)):
        if HEADING_PATTERN.match(lines[i]):
            return i
    return len(lines)


def heading_of(lines, index):
    """指定した行が属する見出しを返す"""
    for i in range(index, -1, -1):
        if HEADING_PATTERN.match(lines[i]):
            return lines[i].strip()
    return None


def rename_sections(pages, renames):
    """config.json の renames にある見出しを、新しい見出しに書き換える"""
    for rename in renames:
        lines = pages.get(rename["page"])
        if lines is None:
            continue
        index = find_heading(lines, rename["from"])
        if index is not None:
            lines[index] = rename["to"]
            print(f"Renamed section: {rename['from']} -> {rename['to']}")


def ensure_sections(pages, sections):
    """config.json にある見出しがページになければ作る"""
    for section in sections:
        lines = pages.get(section["page"])
        if lines is None:
            continue
        if find_heading(lines, section["heading"]) is not None:
            continue
        before = find_heading(lines, section["before"])
        if before is None:
            print(f"Warning: '{section['before']}' が見つからないため '{section['heading']}' を作れません")
            continue
        lines[before:before] = [section["heading"], ""]
        print(f"Created section: {section['page']} {section['heading']}")


def find_entries(pages, article_id):
    """記事の行を全ページから探す。(ページ, 行番号) のリストを返す"""
    found = []
    needle = f"items/{article_id})"
    for key, lines in pages.items():
        for i, line in enumerate(lines):
            # 日付つきの記事の行だけを対象にする（冒頭の枠のリンクは対象外）
            if ENTRY_DATE_PATTERN.match(line) and needle in line:
                found.append((key, i))
    return found


def insert_entry(lines, heading_index, new_line, date_str):
    """見出しの下に、日付の新しい順になる位置で行を入れる"""
    end = section_end(lines, heading_index)
    entry_indexes = [i for i in range(heading_index + 1, end) if lines[i].startswith("- [")]

    if not entry_indexes:
        # 記事がまだない見出し: 見出し、空行、記事、空行の形にする
        position = heading_index + 1
        if position < len(lines) and lines[position].strip() == "":
            position += 1
        else:
            lines.insert(position, "")
            position += 1
        lines.insert(position, new_line)
        if position + 1 >= len(lines) or lines[position + 1].strip() != "":
            lines.insert(position + 1, "")
        return

    for i in entry_indexes:
        match = ENTRY_DATE_PATTERN.match(lines[i])
        if match is None or date_str >= match.group(1):
            lines.insert(i, new_line)
            return

    lines.insert(entry_indexes[-1] + 1, new_line)


def apply_assignments(pages, assignments, article_stats):
    """assignments.json のとおりに記事の行を追加・移動・削除する"""
    changed = 0
    for article_id, assignment in assignments.items():
        target_page = assignment.get("page")
        target_section = assignment.get("section")
        entries = find_entries(pages, article_id)

        # page が null の記事はまとめページに載せない
        if not target_page or not target_section:
            for key, index in sorted(entries, key=lambda e: -e[1]):
                del pages[key][index]
                changed += 1
                print(f"Removed: {article_id}")
            continue

        if target_page not in pages:
            print(f"Warning: 不明なページ {target_page} ({article_id})")
            continue
        if find_heading(pages[target_page], target_section) is None:
            print(f"Warning: 見出し '{target_section}' が {target_page} にありません ({article_id})")
            continue

        # すでに正しい見出しに1行だけあれば何もしない
        if len(entries) == 1:
            key, index = entries[0]
            if key == target_page and heading_of(pages[key], index) == target_section:
                continue

        stats = article_stats.get(article_id, {})
        date_str = (assignment.get("date") or stats.get("created_at") or "")[:10]
        title = stats.get("title") or assignment.get("title")
        if entries:
            # 既存の行をそのまま使う（タイトルのエスケープを保つ）
            key, index = entries[0]
            new_line = pages[key][index]
        elif title and date_str:
            new_line = f"- [{date_str}] [{title}](https://qiita.com/taka_yayoi/items/{article_id})"
        else:
            print(f"Warning: タイトルか日付が分からないため追加できません ({article_id})")
            continue

        match = ENTRY_DATE_PATTERN.match(new_line)
        if match:
            date_str = match.group(1)

        # 同じページ内で行番号がずれないよう、後ろの行から消す
        for key, index in sorted(entries, key=lambda e: -e[1]):
            del pages[key][index]

        lines = pages[target_page]
        insert_entry(lines, find_heading(lines, target_section), new_line, date_str)
        changed += 1
        print(f"Placed: {target_page} {target_section} <- {title or article_id}")

    return changed


def update_quick_links(pages, quick_links):
    """冒頭の「定期的に更新しているページ」の枠を書き出す"""
    if not quick_links:
        return

    block = [":::note", QUICK_LINKS_TITLE, ""]
    for link in quick_links:
        block.append(f"- [{link['title']}]({link['url']}) : {link['description']}")
    block.append(":::")

    for key, lines in pages.items():
        # 既存の枠を消す
        if QUICK_LINKS_TITLE in lines:
            title_index = lines.index(QUICK_LINKS_TITLE)
            start = title_index - 1
            end = title_index
            while end < len(lines) and lines[end].strip() != ":::":
                end += 1
            del lines[start:end + 1]
            if start < len(lines) and lines[start].strip() == "":
                del lines[start]

        # 人気マークの説明の枠の直後に入れる
        if ":::note info" not in lines:
            print(f"Warning: {key} に人気マークの説明の枠がないため、定期更新ページの枠を入れられません")
            continue
        position = lines.index(":::note info")
        while position < len(lines) and lines[position].strip() != ":::":
            position += 1
        lines[position + 1:position + 1] = [""] + block


def update_page_index(pages, page_index):
    """冒頭の「その1〜その4」の案内文を、config.json の内容に合わせる"""
    if not page_index:
        return
    pattern = re.compile(r"^(- \*\*(?:\[)?(その[1-4])(?:（このページ）)?(?:\]\([^)]*\))?\*\* : ).*$")
    for lines in pages.values():
        for i, line in enumerate(lines):
            match = pattern.match(line)
            if match and match.group(2) in page_index:
                lines[i] = match.group(1) + page_index[match.group(2)]


def update_terms(pages, terms):
    """冒頭の「名称が変わった製品・機能」の表を書き出す"""
    if not terms:
        return

    block = [TERMS_SUMMARY, "", "| 以前の名称 | 現在の名称 | 記事のある見出し |", "|---|---|---|"]
    for term in terms:
        block.append(f"| {term['old']} | {term['new']} | {term['where']} |")
    block += ["", "</details>"]

    for key, lines in pages.items():
        # 既存の表を消す
        if TERMS_SUMMARY in lines:
            start = lines.index(TERMS_SUMMARY)
            end = start
            while end < len(lines) and lines[end].strip() != "</details>":
                end += 1
            del lines[start:end + 1]
            if start < len(lines) and lines[start].strip() == "":
                del lines[start]

        # 「定期的に更新しているページ」の枠の直後に入れる
        if QUICK_LINKS_TITLE not in lines:
            print(f"Warning: {key} に定期更新ページの枠がないため、名称の表を入れられません")
            continue
        position = lines.index(QUICK_LINKS_TITLE)
        while position < len(lines) and lines[position].strip() != ":::":
            position += 1
        lines[position + 1:position + 1] = [""] + block


def update_section_notes(pages, section_notes):
    """見出しの直後に、説明文と名称の変遷を引用の形で書き出す。

    見出しの直後 (空行をはさんだ次) にある引用 (> で始まる行) は
    このスクリプトが管理する。もとからある説明文には触らない。
    """
    for key, notes in section_notes.items():
        lines = pages.get(key)
        if lines is None:
            continue
        for heading, note_lines in notes.items():
            index = find_heading(lines, heading)
            if index is None:
                print(f"Warning: 見出し '{heading}' が {key} にないため、説明文を入れられません")
                continue

            # 既存の引用を消す
            start = index + 1
            if start < len(lines) and lines[start].strip() == "":
                start += 1
            end = start
            while end < len(lines) and lines[end].startswith(">"):
                end += 1
            if end > start:
                del lines[start:end]
                if start < len(lines) and lines[start].strip() == "":
                    del lines[start]

            block = [f"> {text}" for text in note_lines]
            if index + 1 < len(lines) and lines[index + 1].strip() == "":
                lines[index + 2:index + 2] = block + [""]
            else:
                lines[index + 1:index + 1] = [""] + block + [""]


def find_article_files():
    """記事ID → ファイルパスの対応を作る（ファイル名が記事IDと違う記事があるため）"""
    files = {}
    id_pattern = re.compile(r"^id: '?([a-f0-9]+)'?\s*$", re.M)
    for filename in os.listdir(PUBLIC_DIR):
        if not filename.endswith(".md"):
            continue
        path = os.path.join(PUBLIC_DIR, filename)
        with open(path, "r", encoding="utf-8") as f:
            head = f.read(2000)
        match = id_pattern.search(head)
        if match:
            files[match.group(1)] = path
    return files


def apply_article_notes(notes):
    """notes.json にある注記を、記事本文の一番上に入れる。

    本文が「:::note warn」で始まり、次の行が「この記事は20」で始まる場合は、
    このスクリプトが入れた注記として扱い、notes.json の内容で置き換える。
    """
    changed = []
    if not notes:
        return changed
    files = find_article_files()
    for article_id, entry in notes.items():
        path = files.get(article_id)
        if path is None:
            print(f"Warning: 注記を入れる記事が見つかりません ({article_id})")
            continue
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
        match = re.match(r"^---\n.*?\n---\n", content, re.S)
        if match is None:
            print(f"Warning: フロントマターが読めないため注記を入れられません ({article_id})")
            continue
        front, body = content[:match.end()], content[match.end():]

        lines = body.split("\n")
        start = 0
        while start < len(lines) and lines[start].strip() == "":
            start += 1
        if (start + 1 < len(lines) and lines[start].strip() == ":::note warn"
                and lines[start + 1].startswith("この記事は20")):
            end = start + 1
            while end < len(lines) and lines[end].strip() != ":::":
                end += 1
            rest = lines[end + 1:]
            while rest and rest[0].strip() == "":
                rest = rest[1:]
        else:
            rest = lines[start:]

        new_content = front + "\n".join(entry["note"] + [""] + rest)
        if new_content != content:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new_content)
            changed.append(os.path.basename(path)[:-3])
            print(f"Note added: {entry.get('title', article_id)}")
    return changed


def today_in_japan():
    return datetime.now(timezone(timedelta(hours=9))).date()


def update_seminar_page(events, today=None):
    """セミナー・ハンズオンまとめページを更新する。

    - seminar_events.json にあってページにないイベントを「開催予定」に足す
    - 開催日を過ぎたイベントを「開催済み」の末尾に移す
    内容が変わったら True を返す。
    """
    path = os.path.join(PUBLIC_DIR, SEMINAR_FILE)
    if not os.path.exists(path):
        return False
    today = today or today_in_japan()
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()
    lines = content.split("\n")

    upcoming_index = find_heading(lines, SEMINAR_UPCOMING_HEADING)
    past_index = find_heading(lines, SEMINAR_PAST_HEADING)
    if upcoming_index is None or past_index is None or past_index < upcoming_index:
        print("Warning: セミナーページの「開催予定」「開催済み」の見出しが見つかりません")
        return False
    footer_index = section_end(lines, past_index)

    def split_blocks(region):
        """日付で始まる行ごとに、イベント1件分の行のまとまりに分ける"""
        head, blocks = [], []
        for line in region:
            match = SEMINAR_ENTRY_PATTERN.match(line)
            if match:
                event_date = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
                blocks.append([event_date, [line]])
            elif blocks:
                blocks[-1][1].append(line)
            else:
                head.append(line)
        for block in blocks:
            while block[1] and block[1][-1].strip() == "":
                block[1].pop()
        return head, blocks

    upcoming_head, upcoming = split_blocks(lines[upcoming_index + 1:past_index])
    past_region = lines[past_index + 1:footer_index]
    while past_region and past_region[-1].strip() == "":
        past_region.pop()

    # 新しいイベントを足す（URL がページにまだないものだけ）
    for event in events:
        if event["url"] in content:
            continue
        match = SEMINAR_ENTRY_PATTERN.match(f"- **{event['when']}")
        if match is None:
            print(f"Warning: 日付が読めないイベントは追加できません ({event['title']})")
            continue
        block = [f"- **{event['when']}** [{event['title']}]({event['url']})"]
        for paragraph in event.get("description", []):
            block += ["", f"    {paragraph}"]
        event_date = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        upcoming.append([event_date, block])
        print(f"Seminar added: {event['title']}")

    upcoming.sort(key=lambda block: block[0])
    finished = [block for block in upcoming if block[0] < today]
    remaining = [block for block in upcoming if block[0] >= today]
    for block in finished:
        print(f"Seminar moved to past: {block[1][0][:80]}")

    def join_blocks(blocks):
        out = []
        for block in blocks:
            out += block[1] + [""]
        return out

    while upcoming_head and upcoming_head[-1].strip() == "":
        upcoming_head.pop()
    new_lines = (
        lines[:upcoming_index + 1]
        + upcoming_head + [""] + join_blocks(remaining)
        + [SEMINAR_PAST_HEADING]
        + past_region + [""] + join_blocks(finished)
        + lines[footer_index:]
    )
    new_content = "\n".join(new_lines)
    if finished or len(remaining) + len(finished) != len(split_blocks(lines[upcoming_index + 1:past_index])[1]):
        with open(path, "w", encoding="utf-8") as f:
            f.write(new_content)
        return True
    return False


def report_unassigned(pages, assignments, article_stats):
    """まとめページにも assignments.json にもない最近の記事を報告する"""
    listed = set()
    for lines in pages.values():
        for line in lines:
            listed.update(ENTRY_ID_PATTERN.findall(line))

    cutoff = (datetime.now() - timedelta(days=UNASSIGNED_WINDOW_DAYS)).isoformat()
    unassigned = []
    for article_id, stats in article_stats.items():
        if article_id in listed or article_id in assignments or article_id in EXCLUDE_IDS:
            continue
        if stats["created_at"] < cutoff:
            continue
        unassigned.append((stats["created_at"][:10], article_id, stats["title"]))

    print(f"Unassigned recent articles: {len(unassigned)}")
    for date_str, article_id, title in sorted(unassigned, reverse=True):
        print(f"  {date_str} {article_id} {title}")


def get_popularity_marker(stats):
    """人気マーカーを取得"""
    likes = stats.get("likes_count", 0)
    views = stats.get("page_views_count", 0)

    if likes >= FIRE_THRESHOLD_LIKES or views >= FIRE_THRESHOLD_VIEWS:
        return " 🔥"
    elif likes >= STAR_THRESHOLD_LIKES or views >= STAR_THRESHOLD_VIEWS:
        return " ⭐"
    return ""


def update_popularity_markers(article_stats):
    """人気マーカーを更新"""
    link_pattern = re.compile(
        r'^(- \[\d{4}-\d{2}-\d{2}\] \[.*?\]\(https://qiita\.com/taka_yayoi/items/([a-f0-9]+)\))( [🔥⭐])?(.*)$'
    )

    for matome_file in MATOME_FILES.values():
        filepath = os.path.join(PUBLIC_DIR, matome_file)
        if not os.path.exists(filepath):
            continue

        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()

        lines = content.split("\n")
        new_lines = []

        for line in lines:
            match = link_pattern.match(line)
            if match:
                link_part = match.group(1)
                article_id = match.group(2)
                suffix = match.group(4) or ""

                if article_id in article_stats:
                    marker = get_popularity_marker(article_stats[article_id])
                    line = f"{link_part}{marker}{suffix}"

            new_lines.append(line)

        with open(filepath, "w", encoding="utf-8") as f:
            f.write("\n".join(new_lines))


def main():
    # 1. 記事統計を取得
    article_stats = fetch_article_stats()
    if not article_stats:
        # ローカルのファイルから読み込み
        if os.path.exists("article_stats.json"):
            with open("article_stats.json", "r", encoding="utf-8") as f:
                article_stats = json.load(f)

    # 2. 対応表と設定を読む
    assignments = load_json(ASSIGNMENTS_FILE, {})
    config = load_json(CONFIG_FILE, {})
    print(f"Assignments: {len(assignments)}")

    # 3. 見出しを用意し、対応表のとおりに記事を配置する
    pages = load_pages()
    rename_sections(pages, config.get("renames", []))
    ensure_sections(pages, config.get("sections", []))
    changed = apply_assignments(pages, assignments, article_stats)
    print(f"Changed entries: {changed}")

    # 4. 定期的に更新しているページの枠を書き出す
    update_quick_links(pages, config.get("quick_links", []))

    # 5. 名称の表と、見出しごとの説明文を書き出す
    update_page_index(pages, config.get("page_index", {}))
    update_terms(pages, config.get("terms", []))
    update_section_notes(pages, config.get("section_notes", {}))
    save_pages(pages)

    # 古くなった記事の冒頭に注記を入れる
    changed_articles = apply_article_notes(load_json(NOTES_FILE, {}))
    # セミナー・ハンズオンまとめページを更新する
    if update_seminar_page(load_json(SEMINAR_EVENTS_FILE, [])):
        changed_articles.append(SEMINAR_FILE[:-3])

    with open(CHANGED_ARTICLES_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(changed_articles) + ("\n" if changed_articles else ""))
    print(f"Articles with new or updated notes: {len(changed_articles)}")

    # 6. 対応表にない最近の記事を報告する
    report_unassigned(pages, assignments, article_stats)

    # 7. 人気マーカーを更新
    print("Updating popularity markers...")
    update_popularity_markers(article_stats)

    print("Done!")


if __name__ == "__main__":
    main()
