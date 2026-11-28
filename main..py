import os
import requests
import datetime as dt
from zoneinfo import ZoneInfo
from pathlib import Path
# from dotenv import load_dotenv
from gen_advent_reading import (
    CARDS_DIR,
    create_content,
    extract_date_string,
    fetch_index_card_map,
    save_card_image,
)

# load_dotenv()
PUSHOVER_TOKEN = os.getenv('PUSHOVER_TOKEN')
PUSHOVER_USER = os.getenv('PUSHOVER_USER')

if not PUSHOVER_TOKEN or not PUSHOVER_USER:
    raise RuntimeError('Missing PUSHOVER_TOKEN or PUSHOVER_USER in .env')

START_DATE = '20261129'
END_DATE = '20270106'

tz = ZoneInfo('Asia/Hong_Kong')
today = dt.datetime.now(tz).strftime('%Y%m%d')

if today < START_DATE or today > END_DATE:
    raise SystemExit(
        f'Today {today} is outside Advent range {START_DATE}-{END_DATE}; skip.'
    )


url = f'https://www.hkcps.hk/hk-cps/2026advent/advent{today}/'
# url = f'https://www.hkcps.hk/hk-cps/2026advent/introduction/'
# url = f'https://www.hkcps.hk/hk-cps/2026advent/advent20261129/'

message = create_content(url, date_string=today)
print(message)

CARDS_DIR.mkdir(parents=True, exist_ok=True)
date_string = extract_date_string(url) or today
final_name = f'advent_{date_string}.txt'
final_path = CARDS_DIR / final_name

card_map = fetch_index_card_map()
card_url = card_map.get(date_string)
if card_url:
    card_path = save_card_image(date_string, card_url)
    print(f'Saved {card_path}')


def send_pushover_message(message: str):
    response = requests.post(
        'https://api.pushover.net/1/messages.json',
        data={
            'token': PUSHOVER_TOKEN,
            'user': PUSHOVER_USER,
            'message': message,
        },
        timeout=20,
    )
    response.raise_for_status()
    return response.json()


response = send_pushover_message(message)
print(f"pushover status: {response.get('status')}")

# Save the exact final message that was pushed.
final_path.write_text(message, encoding='utf-8')
print(f'Saved final push message to {final_path}')
