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
TARGETS = """0100 0200 0300 0500 0700 0800
0101 0202 0303 0505 0707 0808
1010 2020 3030 5050 7070 8080
0110 0220 0330 0550 0770 0880
1001 2002 3003 5005 7007 8008""".split()
PRESET = frozenset(TARGETS)
GROUPS = ("0·0·","·0·0","0··0","·00·")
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

class SiteIssue(Exception):
    pass

def form(page, mask, kind, url=URL, timeout=120000):
    from playwright.sync_api import TimeoutError as BrowserTimeout
    began=time.monotonic()
    stage="відкриття сайту"
    def step(label):
        nonlocal stage
        stage=label
        print(f"MVS +{time.monotonic()-began:.1f}s: {stage}",flush=True)
    page.set_default_timeout(timeout)
    try:
        step("відкриття сайту")
        response=page.goto(url,wait_until="domcontentloaded",timeout=timeout)
        if response and response.status>=400:
            raise SiteIssue(f"Сайт МВС повернув HTTP {response.status}")
        step("вибір області")
        page.locator("#regionId").select_option(label=REGION)
        step("завантаження сервісних центрів")
        page.locator("#tscId:enabled").wait_for()
        step("вибір типу транспорту")
        values={"Легкові й вантажні":"light_car_and_truck","Електромобілі":"electric_car",
                "Мотоцикли":"motorbike","Мопеди":"moped","Електромотоцикли":"electric_motorcycle",
                "Електромопеди":"electric_moped","Причепи":"prichip","Усі типи":"all"}
        require(kind in values,"Невідома категорія транспорту.")
        field=f'input[name="vehicleType"][value="{values[kind]}"]'
        radio=page.locator(field)
        label=page.locator(f"label:has({field})")
        label.wait_for(state="visible",timeout=15000)
        require(clean(label.inner_text())==kind,"МВС змінило підпис категорії.")
        if not radio.is_checked(timeout=5000):
            step("натискання категорії транспорту")
            label.click(timeout=10000)
        step("підтвердження типу транспорту")
        page.locator(field+":checked").wait_for(state="attached",timeout=5000)
        boxes=[page.get_by_role("textbox",name=f"Цифра {i} з 4") for i in range(1,5)]
        step("заповнення цифр")
        for box,d in zip(boxes,mask):
            if d!="·": box.fill(d)
        step("готовність кнопки пошуку")
        page.locator("#lp-submit-btn:enabled").wait_for()
        require([b.input_value() for b in boxes]==[d.replace("·","") for d in mask]
                and radio.is_checked()
                and clean(page.locator("#regionId option:checked").text_content())==REGION
                and clean(page.locator("#tscId option:checked").text_content())==ALL,
                "Форма не підтвердила параметри пошуку.")
        step("натискання кнопки пошуку")
        page.locator("#lp-submit-btn").click()
        step("очікування відповіді МВС")
        deadline=time.monotonic()+timeout/1000
        hits,start,expected={},1,None
        reason="Відповідь не надійшла."
        while time.monotonic()<deadline:
            raw=page.locator("body").inner_text()
            try:
                part,last,total=parse_page(raw,start,mask,kind)
            except Incomplete as e:
                reason=("Сайт ще виконує перевірку." if "Перевірка…" in raw else str(e))
                page.wait_for_timeout(500)
                continue
            require(expected in (None,total),"Кількість результатів змінилася.")
            hits.update(part)
            if last==total:
                step("отримано повну відповідь")
                return hits
            expected,start=total,last+1
            step("перехід на наступну сторінку")
            page.get_by_text("›",exact=True).filter(visible=True).first.click()
            step("читання наступної сторінки")
        raise SiteIssue(f"{stage} — минуло {timeout//1000} с. {reason}")
    except BrowserTimeout:
        raise SiteIssue(f"{stage} — перевищено час очікування. Від початку запиту {time.monotonic()-began:.0f} с.") from None
    except (SiteIssue,Incomplete):
        raise
    except Exception as exc:
        code=re.search(r"net::ERR_[A-Z_]+",str(exc))
        raise SiteIssue(stage+" — "+(code[0] if code else type(exc).__name__)) from None

def masks(numbers):
    left=set(numbers)
    for mask in GROUPS:
        group={n for n in left if re.fullmatch(mask.replace("·","[0-9]"),n)}
        if len(group)>=2:
            yield mask
            left-=group
    while left:
        first=min(left)
        choices=[first[:i]+"·"+first[i+1:] for i in range(4)]
        groups=[{n for n in left if re.fullmatch(m.replace("·","."),n)} for m in choices]
        i=max(range(4),key=lambda i:len(groups[i]))
        yield choices[i] if len(groups[i])>1 else first
        left-=groups[i]

def filter_hits(hits,numbers,kind):
    wanted=set(numbers)
    result={}
    for key,hit in hits.items():
        digits=hit["plate"].split()[1]
        if digits not in wanted:
            continue
        if digits in PRESET and kind==AUTO:
            price="".join(hit["price"].split()).replace(",",".")
            if not re.fullmatch(r"4800(?:[.]0{1,2})?₴",price):
                continue
        result[key]=hit
    return result

def search(numbers,kind):
    from playwright.sync_api import sync_playwright
    out={}
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        try:
            page=browser.new_page(locale="uk-UA",viewport={"width":1440,"height":960})
            for i,mask in enumerate(masks(numbers)):
                if i: page.goto("about:blank")
                if i: time.sleep(2)
                hits=form(page,mask,kind)
                out.update(filter_hits(hits,numbers,kind))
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

def migrate(s):
    if s and not s.get("preset_4800_v6"):
        s.update(numbers=TARGETS.copy(),kind=AUTO,on=True,mode="",error=False,preset_4800_v6=True)
        s["seen"]=[key for key in s["seen"] if key.split()[1] in PRESET]
    return s

def initial(owner):
    return dict(owner=owner, preset_4800_v6=True, on=False, numbers=TARGETS.copy(), kind=TYPES[0],
                mode="", seen=[], error=False, once=False, last=-1)

def info(s):
    return ("🟢 Пошук увімкнено" if s["on"] else "⏸ Пошук на паузі")+(
        "\nЗакарпатська область • усі ТСЦ\n"+s["kind"]+"\nКомбінацій у списку — "+str(len(s["numbers"]))+"\n"+
        ("Для номерів із набору 30 діє ціна 4 800 грн.\n" if s["kind"]==AUTO and PRESET.intersection(s["numbers"]) else "")+
        "\n".join(" ".join(s["numbers"][i:i+6]) for i in range(0,len(s["numbers"]),6))+
        "\nПеревірка за розкладом • приблизно кожні 15 хв. Сповіщення лише про нові номери."+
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
    if old[0]!=s["kind"]:
        s.update(seen=[],error=False)
    elif old[1]!=s["numbers"]:
        s["seen"]=[k for k in s["seen"] if k.split()[1] in s["numbers"]]
    s["mode"]=""
    return info(s),MAIN

def api(method,**data):
    url="https://api.telegram.org/bot"+os.environ["TELEGRAM_BOT_TOKEN"].strip()+"/"+method
    req=urllib.request.Request(url,json.dumps(data).encode(),{"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=25) as r:
        out=json.load(r)
    if not out["ok"]: raise RuntimeError("Telegram")
    return out["result"]

def send(uid,text,keys=MAIN,*,notify=False):
    api("sendMessage",chat_id=uid,text=text,disable_notification=not notify,reply_markup=dict(
        keyboard=keys,resize_keyboard=True,is_persistent=True),
        link_preview_options={"is_disabled":True})

def check(s,lookup=search):
    if not (s["on"] or s["once"]): return True
    manual=s["once"]
    state="🟢 Автопошук увімкнено" if s["on"] else "⏸ Автопошук на паузі"
    s["once"]=False
    try:
        hits=filter_hits(lookup(s["numbers"],s["kind"]),s["numbers"],s["kind"])
    except Exception as e:
        reason=str(e) if isinstance(e,(SiteIssue,Incomplete)) else type(e).__name__
        print("MVS:",reason,flush=True)
        if manual:
            send(s["owner"],f"⚠️ Перевірка не вдалася • {stamp()}\n{reason}\nНаявність номерів невідома.\n{state}")
        s["error"]=True
        return False
    lines=[]
    for k,v in hits.items():
        if manual or k not in s["seen"]:
            c=v["center"]
            lines.append(f'{v["plate"]} • {v["price"]}\nТСЦ {c} {CITIES.get(c,"")}')
    if manual and not lines:
        send(s["owner"],f"🔎 Перевірено • {stamp()}\nЗакарпатська область • {s['kind']}\nЗбігів немає.\n{state}")
    title="🔎 Результат перевірки" if manual else "🚗 Нові вільні номери"
    for i in range(0,len(lines),30):
        send(s["owner"],title+" • "+stamp()+" • "+s["kind"]+"\n"+"\n".join(lines[i:i+30])+"\n"+state+"\n"+URL,notify=any(k not in s["seen"] for k in hits))
    s.update(seen=sorted(hits),error=False)
    return True

def run():
    key=os.environ["TELEGRAM_BOT_TOKEN"].strip()
    if not key: raise ValueError("token")
    cipher=Fernet(base64.urlsafe_b64encode(hashlib.sha256(("NomerBot-v1:"+key).encode()).digest()))
    old=cipher.decrypt(FILE.read_bytes()) if FILE.exists() else b""
    s=migrate(json.loads(old)) if old else None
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
            reply=handle(s,t)
            if t not in (CHECK,"/check"):
                send(uid,*reply)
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
