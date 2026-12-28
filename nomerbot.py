"""Вільні номери Закарпаття. Публічна форма МВС, тільки перегляд."""
import json
import os
import re
import secrets
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

URL = "https://solutions.mvs.gov.ua/check-leisure-license-plates"
TARGETS = "0100 0200 0300 0400 0500 0700 0800 0900".split()
ALL = "Усі ТСЦ МВС області"
AUTO = "Легкові й вантажні"
REGION = "Закарпатська"
INTERVAL = 900
STATE = Path(__file__).resolve().parent / "history.json"
CITIES = {"2141":"Ужгород", "2142":"Мукачівський район", "2143":"Тячів",
          "2144":"Хуст", "2146":"Іршава", "2147":"Берегове"}
EMPTY = "Вільних знаків з комбінацією 0·00 немає"
FOUND = "Доступні номерні знаки з комбінацією 0·00"
ROW = re.compile(r"(?<!\w)UA\s+([A-ZА-ЯІЇЄҐ]{2})\s*(\d{4})\s*([A-ZА-ЯІЇЄҐ]{2})"
                 r"\s+([\d ]+(?:[.,]\d+)?)\s*(?:₴|грн\.?)\s*(?:комбінація\s*)?"
                 r"ТСЦ МВС\s*№?\s*(\d{4})(?!\d)")
PAGER = re.compile(r"Показано\s+(\d+)\s*[–—-]\s*(\d+)\s+з\s+(\d+)")
class Incomplete(Exception):
    pass

def require(ok, msg):
    if not ok:
        raise Incomplete(msg)

def stamp():
    return datetime.now(ZoneInfo("Europe/Kyiv")).strftime("%d.%m.%Y %H:%M")

def clean(s):
    return " ".join(s.replace("\xad","").split())

TYPES = ["Легкові й вантажні","Електромобілі","Мотоцикли","Мопеди","Електромотоцикли","Електромопеди","Причепи","Усі типи"]

def parse_page(raw, start=1, mask="0·00", kind=AUTO):
    EMPTY = "Вільних знаків з комбінацією "+mask+" немає"
    FOUND = "Доступні номерні знаки з комбінацією "+mask
    text = clean(raw)
    if EMPTY in text:
        require(start == 1 and f"{REGION} · {ALL} · {kind}" in text and FOUND not in text
                and not ROW.search(text), "Не вдалося підтвердити параметри пошуку.")
        return {}, 0, 0
    total = re.search(r"Всього номерних знаків\s+(\d+)", text)
    require((FOUND in text or f"Доступний номерний знак з комбінацією {mask}" in text) and total, "Сервіс ще не надав повного результату.")
    total = int(total[1])
    pager = PAGER.search(text)
    first, last, count = map(int, pager.groups()) if pager else (1,total,total)
    require(first == start and count == total and first <= last <= total, "Неповна сторінка.")
    hits = {}
    rows = ROW.findall(text)
    require(len(rows) == last-first+1, "Не всі рядки прочитані.")
    for left, digits, right, cost, center in rows:
        require(re.fullmatch(mask.replace("·","[0-9]"), digits) and center.startswith("21"), "Інший регіон чи маска.")
        plate = f"{left} {digits} {right}"
        hits[plate+"@"+center] = {"plate":plate, "center":center, "price":cost.strip()+" ₴"}
    return hits, last, total

def form(page, mask, kind, url=URL, timeout=35000):
    page.set_default_timeout(min(timeout,25000))
    page.goto(url, wait_until="domcontentloaded",timeout=timeout)
    page.locator("#regionId").select_option(label=REGION)
    page.locator("#tscId:enabled").wait_for()
    pattern = re.compile("^"+"\u00ad?".join(map(re.escape,kind))+"$")
    page.get_by_text(pattern).filter(visible=True).first.click()
    boxes = [page.get_by_role("textbox", name=f"Цифра {i} з 4") for i in range(1,5)]
    for i,d in enumerate(mask):
        if d!="·": boxes[i].fill(d)
    page.locator("#lp-submit-btn:enabled").wait_for()
    require([b.input_value() for b in boxes] == [d.replace("·","") for d in mask]
            and page.get_by_role("radio", name=pattern).is_checked()
            and clean(page.locator("#regionId option:checked").text_content()) == REGION
            and clean(page.locator("#tscId option:checked").text_content()) == ALL,
            "Неправильні параметри пошуку.")
    page.locator("#lp-submit-btn").click()
    # Чекаємо на відповідь самої сторінки. З елементами верифікації не взаємодіємо.
    deadline = time.monotonic()+timeout/1000
    hits, start, expected = {}, 1, None
    while time.monotonic() < deadline:
        raw = page.locator("body").inner_text()
        try:
            part, last, total = parse_page(raw, start, mask, kind)
        except Incomplete:
            page.wait_for_timeout(500)
            continue
        require(expected in (None,total), "Кількість результатів змінилася.")
        hits.update(part)
        if last == total:
            return hits
        expected, start = total, last+1
        page.get_by_text("›",exact=True).filter(visible=True).first.click()
    raise Incomplete("Немає повної відповіді МВС. Перевір сайт вручну.")


def masks(numbers):
    left=set(numbers)
    while left:
        first=min(left)
        choices=[first[:i]+"·"+first[i+1:] for i in range(4)]
        groups=[{n for n in left if re.fullmatch(m.replace("·","."),n)} for m in choices]
        i=max(range(4),key=lambda i:len(groups[i]))
        yield choices[i] if len(groups[i])>1 else first
        left-=groups[i]

def search(numbers,kind):
    from playwright.sync_api import sync_playwright
    out={}
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        try:
            page=browser.new_page(locale="uk-UA",viewport={"width":1440,"height":960})
            for i,mask in enumerate(masks(numbers)):
                if i: time.sleep(2)
                hits=form(page,mask,kind)
                out.update({k:v for k,v in hits.items() if v["plate"].split()[1] in numbers})
        finally:
            browser.close()
    return out
import base64, hashlib, json, os, re, secrets, subprocess, sys, urllib.request
from pathlib import Path
from cryptography.fernet import Fernet

ON,OFF="▶️ Увімкнути","⏸ Пауза"
NUM,TYPE="🔢 Номери","🚗 Тип транспорту"
CHECK,STATUS="🔎 Перевірити раз","📋 Мої настройки"
BACK,DEFAULT="⬅️ Меню","↩️ Початкові номери"
ADD,DEL,SET="➕ Додати","➖ Прибрати","✏️ Замінити"
MAIN=[[ON,OFF],[NUM,TYPE],[CHECK,STATUS]]
EDIT=[[ADD,DEL],[SET,DEFAULT],[BACK]]
CATS=[TYPES[i:i+2] for i in range(0,len(TYPES),2)]+[[BACK]]
FILE=Path("settings.enc")

def initial(owner):
    return dict(owner=owner, on=False, numbers=TARGETS.copy(), kind=TYPES[0],
                mode="", seen=[], error=False, once=False, last=-1)

def info(s):
    return ("🟢 Пошук увімкнено" if s["on"] else "⏸ Пошук на паузі")+(
        "\nЗакарпатська область • усі ТСЦ\n"+s["kind"]+"\n"+"  ".join(s["numbers"])+
        "\nКоманди обробляються за розкладом, орієнтовно кожні 15 хв."+
        ("\n⚠️ Остання спроба перевірки не вдалася." if s["error"] else ""))

def handle(s,t):
    old=(s["kind"],s["numbers"])
    if t in (OFF,"/off"):
        s.update(on=False,once=False)
    elif t in (ON,"/on"):
        s["on"]=True
    elif t in (CHECK,"/check"):
        s["once"]=True
    elif t in (TYPE,"/type"):
        s["mode"]=""
        return "Вибери категорію МВС. Зараз — "+s["kind"],CATS
    elif t in TYPES:
        s["kind"]=t
    elif t in (NUM,"/numbers"):
        s["mode"]=""
        return "Шукаю  "+"  ".join(s["numbers"])+"\nМожна одразу надіслати +7777 або -0100.",EDIT
    elif t in (ADD,DEL,SET):
        s["mode"]=t
        return t+" • Надішли чотири цифри або список через пробіл, наприклад 0100 7777.",[[BACK]]
    elif t==DEFAULT:
        s["numbers"]=TARGETS.copy()
    elif t not in (BACK,STATUS,"/menu","/start","/status","/help"):
        op={"+":ADD,"-":DEL,"=":SET}.get(t[:1],s["mode"])
        if t[:1] in ("+","-","="): t=t[1:].strip()
        if not op:
            return "Вибери дію або надішли +7777, -0100 чи =0100 7777.",MAIN
        vals=re.split(r"[,;\s]+",t)
        if not all(re.fullmatch("[0-9]{4}",n) for n in vals):
            return "Кожен номер має містити 4 цифри. Список залишився без змін.",EDIT
        ns=sorted(set(s["numbers"]).union(vals) if op==ADD else
                  set(s["numbers"]).difference(vals) if op==DEL else set(vals))
        if not ns or len(list(masks(ns)))>12:
            return "Залиши хоча б один номер. За один запуск доступно до 12 запитів до МВС.",EDIT
        s["numbers"]=ns
    if old!=(s["kind"],s["numbers"]):
        s.update(seen=[],error=False)
    s["mode"]=""
    return info(s),MAIN

def api(method,**data):
    url="https://api.telegram.org/bot"+os.environ["TELEGRAM_BOT_TOKEN"].strip()+"/"+method
    req=urllib.request.Request(url,json.dumps(data).encode(),{"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=25) as r:
        out=json.load(r)
    if not out["ok"]: raise RuntimeError("Telegram")
    return out["result"]

def send(uid,text,keys=MAIN):
    api("sendMessage",chat_id=uid,text=text,reply_markup=dict(
        keyboard=keys,resize_keyboard=True,is_persistent=True),
        link_preview_options={"is_disabled":True})

def check(s,lookup=search):
    if not (s["on"] or s["once"]): return True
    manual=s["once"]
    s["once"]=False
    try:
        hits=lookup(s["numbers"],s["kind"])
    except Exception as e:
        print("MVS:",type(e).__name__)
        if manual or not s["error"]:
            send(s["owner"],"⚠️ Не отримав повної відповіді МВС. Попередні результати збережено.\n"+URL)
        s["error"]=True
        return False
    lines=[]
    for k,v in hits.items():
        if manual or k not in s["seen"]:
            c=v["center"]
            lines.append(f'{v["plate"]} • {v["price"]}\nТСЦ {c} {CITIES.get(c,"")}')
    if lines or manual or s["error"]:
        if not lines: lines=["Нових збігів немає." if hits else "Збігів немає."]
        for i in range(0,len(lines),30):
            send(s["owner"],stamp()+" • "+s["kind"]+"\n"+"\n".join(lines[i:i+30])+"\n"+URL)
    s.update(seen=sorted(hits),error=False)
    return True

def run():
    key=os.environ["TELEGRAM_BOT_TOKEN"].strip()
    if not key: raise ValueError("token")
    cipher=Fernet(base64.urlsafe_b64encode(hashlib.sha256(("NomerBot-v1:"+key).encode()).digest()))
    old=cipher.decrypt(FILE.read_bytes()) if FILE.exists() else b""
    s=json.loads(old) if old else None
    code=os.getenv("PAIR_CODE","").strip()
    if not s and not re.fullmatch("[a-zA-Z0-9]{16,64}",code):
        sys.exit("Set PAIR_CODE (16-64 letters and digits) in Actions secrets.")
    events=api("getUpdates",allowed_updates=["message"],timeout=0)
    for event in events:
        msg=event.get("message",{})
        uid=msg.get("chat",{}).get("id")
        t=msg.get("text","").strip()
        if not t or msg["chat"]["type"]!="private" or uid!=msg.get("from",{}).get("id"): continue
        if not s:
            if not secrets.compare_digest(t.encode(),("/start "+code).encode()): continue
            s=initial(uid)
            send(uid,"✅ Чат підключено. Натисни ▶️ Увімкнути.\n"+info(s))
        elif uid==s["owner"] and msg["message_id"]>s["last"]:
            send(uid,*handle(s,t))
        else: continue
        s["last"]=msg["message_id"]
    ok=True
    if s:
        ok=check(s)
        data=json.dumps(s,sort_keys=True).encode()
        if data!=old:
            FILE.write_bytes(cipher.encrypt(data))
            for args in (["add","settings.enc"],["commit","-m","Update encrypted bot state"],["push","origin","HEAD:refs/heads/"+os.environ["BOT_BRANCH"]]):
                subprocess.run(["git",*args],check=True)
    if events: api("getUpdates",offset=events[-1]["update_id"]+1,limit=1,timeout=0)
    return 0 if ok else 1

if __name__=="__main__":
    try: sys.exit(run())
    except Exception as exc:
        sys.exit("Bot failed: "+type(exc).__name__)
