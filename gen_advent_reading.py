import json
import re
import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo
import requests
from bs4 import BeautifulSoup


PROJECT_ROOT = Path(__file__).resolve().parent
URLS_FILE = PROJECT_ROOT / 'advent_urls.txt'
META_FILE = PROJECT_ROOT / 'advent_meta.json'
OUTPUT_DIR = PROJECT_ROOT / 'outputs'
CARDS_DIR = OUTPUT_DIR / 'advent_cards'
ADVENT_INDEX_URL = 'https://www.hkcps.hk/hk-cps/2026Advent/'
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
CARDS_DIR.mkdir(parents=True, exist_ok=True)

_card_meta_cache: dict[str, dict[str, str]] | None = None


def extract_date_string(url: str) -> str | None:
    match = re.search(r'advent(\d{8})', url)
    return match.group(1) if match else None


def is_introduction_url(url: str) -> bool:
    return 'introduction' in url.rstrip('/').split('/')[-1]


def format_date(date_string: str) -> str:
    return f'{date_string[6:8]}/{date_string[4:6]}/{date_string[:4]}'


def extract_labeled_line(lines: list[str], label: str) -> str | None:
    pattern = re.compile(rf'^{label}\s*[:：]\s*(.+)$')
    for line in lines:
        match = pattern.match(line)
        if match:
            return f'{label}：{match.group(1).strip()}'
    return None


def normalize_share(text: str) -> str:
    text = text.strip()
    text = re.sub(r'^分享\s*[:：]\s*', '', text)
    text = text.replace('(', '（').replace(')', '）')
    text = re.sub(r'\s+（', '（', text)
    text = text.replace('（協同堂）', '（香港路德會協同堂）')
    if not text.startswith('分享'):
        text = f'分享：{text}'
    return text


def extract_title_and_occasion(soup: BeautifulSoup) -> tuple[str, str]:
    title = '2026年將臨期與聖誕期靈修日程'
    occasion = ''

    h1 = soup.find('h1')
    if h1:
        raw = re.sub(r'\s+', ' ', h1.get_text(' ', strip=True)
                     ).replace('–', '-').strip()
        # Some pages duplicate the h1 text with or without a space.
        half = len(raw) // 2
        if raw[:half].strip() == raw[half:].strip():
            raw = raw[:half].strip()
        elif raw.count(title) >= 2:
            raw = title

        match = re.search(
            r'(將臨期與聖誕期靈修日程|將臨期靈修日程)\s*-?\s*(?:(\d{1,2}/\d{1,2}/\d{4})\s*)?(.*)$',
            raw,
        )
        if match:
            title = '2026年將臨期與聖誕期靈修日程'
            occasion = (match.group(3) or '').strip(' -–')
            if occasion in {title, match.group(1), f'2026年{match.group(1)}'}:
                occasion = ''
        elif '將臨期' in raw:
            title = '2026年將臨期與聖誕期靈修日程'

    return title, occasion


def extract_cover_paragraphs(soup: BeautifulSoup) -> list[str]:
    container = soup.find('div', class_='wp-block-cover__inner-container')
    if not container:
        return []
    return [p.get_text(strip=True) for p in container.find_all('p') if p.get_text(strip=True)]


def extract_first_cover_line(soup: BeautifulSoup) -> str | None:
    paragraphs = extract_cover_paragraphs(soup)
    if not paragraphs:
        return None
    first = paragraphs[0].strip()
    # Daily pages usually start with 主題; that belongs on the 主題 line.
    if first.startswith('主題'):
        return None
    return first or None


def extract_topic_share_occasion(
    soup: BeautifulSoup,
) -> tuple[str | None, str | None, str | None]:
    paragraphs = extract_cover_paragraphs(soup)
    if not paragraphs:
        return None, None, None
    if any('是日靈修日程將於當天發放' in p for p in paragraphs):
        return None, None, None

    first_cover = extract_first_cover_line(soup)

    # Introduction / day label first: 序 or liturgical day, then author, then topic.
    if first_cover and len(paragraphs) >= 3 and not paragraphs[1].startswith('主題'):
        occasion = first_cover
        share_text = normalize_share(paragraphs[1])
        topic_text = paragraphs[2]
        if not topic_text.startswith('主題'):
            topic_text = f'主題：{topic_text}'
        return topic_text, share_text, occasion

    if len(paragraphs) < 2:
        return None, None, None

    topic_text = paragraphs[0]
    share_text = paragraphs[1]
    if not topic_text.startswith('主題'):
        topic_text = f'主題：{topic_text}'
    share_text = normalize_share(share_text)
    return topic_text, share_text, first_cover


def extract_placeholder_message(soup: BeautifulSoup) -> list[str] | None:
    paragraphs = extract_cover_paragraphs(soup)
    if any('是日靈修日程將於當天發放' in p for p in paragraphs):
        return paragraphs
    return None


def extract_audio_url(soup: BeautifulSoup) -> str | None:
    audio_block = soup.find(class_='wp-block-audio')
    if not audio_block:
        return None
    audio_tag = audio_block.find('audio', src=True)
    if audio_tag:
        return audio_tag['src'].strip()
    link = audio_block.find('a', href=True)
    if link:
        return link['href'].strip()
    source = audio_block.find('source', src=True)
    if source:
        return source['src'].strip()
    return None


def load_meta_file() -> dict[str, dict[str, str]]:
    if not META_FILE.exists():
        return {}
    with open(META_FILE, 'r', encoding='utf-8') as file:
        data = json.load(file)
    return data if isinstance(data, dict) else {}


def fetch_card_meta_from_index() -> dict[str, dict[str, str]]:
    """Best-effort map from Advent index card images is optional.

    Theme is usually only on the daily page. Occasion/share can be supplied via
    advent_meta.json when pages are still unpublished.
    """
    return load_meta_file()


def get_card_meta(date_string: str) -> dict[str, str]:
    global _card_meta_cache
    if _card_meta_cache is None:
        _card_meta_cache = fetch_card_meta_from_index()
    return _card_meta_cache.get(date_string, {})


def fetch_page(url: str) -> BeautifulSoup:
    # Site returns HTTP 404 for unpublished daily pages, but still includes
    # a placeholder message in the HTML body.
    response = requests.get(url, timeout=20)
    if response.status_code not in (200, 404):
        response.raise_for_status()
    return BeautifulSoup(response.text, 'html.parser')


def create_content(url: str, date_string: str | None = None) -> str:
    soup = fetch_page(url)
    lines = [line.strip() for line in soup.get_text(
        '\n').splitlines() if line.strip()]
    # Prefer URL date, then caller override, then today's Hong Kong date.
    date_string = extract_date_string(url) or date_string or dt.datetime.now(
        ZoneInfo('Asia/Hong_Kong')
    ).strftime('%Y%m%d')
    card_meta = get_card_meta(date_string) if date_string else {}

    title, occasion_from_title = extract_title_and_occasion(soup)
    topic, share, occasion_from_cover = extract_topic_share_occasion(soup)
    first_cover_line = extract_first_cover_line(soup)

    if not topic:
        topic = extract_labeled_line(
            lines, '主題') or card_meta.get('topic') or '主題：'
        if topic and not topic.startswith('主題'):
            topic = f'主題：{topic}'
    if not share:
        share = extract_labeled_line(
            lines, '分享') or card_meta.get('share') or '分享：'
        if share:
            share = normalize_share(share)

    # Prefer the first cover-container line (e.g. 序) after the date.
    after_date_line = (
        first_cover_line
        or occasion_from_cover
        or occasion_from_title
        or card_meta.get('occasion', '')
    )

    if date_string:
        parts = [f'{title} ({format_date(date_string)})']
    else:
        parts = [title]
    if after_date_line:
        parts.append(after_date_line)
    parts.extend([topic, share])

    parts.append(f'原文：{url}')

    audio_url = extract_audio_url(soup)
    if audio_url:
        parts.append(f'收聽：{audio_url}')
    else:
        parts.append('收聽：')

    parts.extend([
        '',
        '©️路德會文字部',
    ])
    return '\n'.join(parts) + '\n'


def fetch_index_card_map() -> dict[str, str]:
    """Map date_string -> original card PNG URL from Advent index gallery."""
    response = requests.get(ADVENT_INDEX_URL, timeout=20)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, 'html.parser')
    card_map: dict[str, str] = {}
    for a in soup.select('a.fg-thumb[href]'):
        href = a.get('href', '')
        date_string = extract_date_string(href)
        if not date_string:
            continue
        img = a.find('img')
        src = img.get('src') if img else ''
        match = re.search(r'(2026-Advent-\d+)', src or '')
        if not match:
            continue
        card_map[date_string] = (
            f'https://www.hkcps.hk/hk-cps/wp-content/uploads/2026/11/{match.group(1)}.png'
        )
    return card_map


def save_card_image(date_string: str, card_url: str) -> Path:
    card_path = CARDS_DIR / f'{date_string}.png'
    response = requests.get(card_url, timeout=30)
    response.raise_for_status()
    card_path.write_bytes(response.content)
    return card_path


def create_content_files(
    start_date: str = '20261129',
    end_date: str = '20270106',
) -> None:
    if not URLS_FILE.exists():
        raise FileNotFoundError('advent_urls.txt not found')

    with open(URLS_FILE, 'r', encoding='utf-8') as file:
        urls = [line.strip() for line in file.readlines() if line.strip()]

    card_map = fetch_index_card_map()

    for url in urls:
        date_string = extract_date_string(url)
        if not date_string:
            continue
        if date_string < start_date or date_string > end_date:
            continue

        content = create_content(url)
        stem = f'advent_{date_string}'
        for folder in (OUTPUT_DIR, CARDS_DIR):
            output_path = folder / f'{stem}.txt'
            output_path.write_text(content, encoding='utf-8')
            print(f'Wrote {output_path}')

        card_url = card_map.get(date_string)
        if card_url:
            card_path = save_card_image(date_string, card_url)
            print(f'Wrote {card_path}')
        else:
            print(f'No card image found for {date_string}')


if __name__ == '__main__':
    create_content_files()
