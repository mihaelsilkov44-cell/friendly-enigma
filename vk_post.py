"""Публикация объявлений в сообществах VK. По умолчанию работает офлайн."""
import argparse
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import random
import re
import sqlite3
import sys
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
import uuid

STOP = {5, 6, 9, 14, 17, 27, 29}
ROOT = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent


class VkError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(f"VK {code}: {message}")


def request(req):
    try:
        with urlopen(req, timeout=60) as response:
            data = json.load(response)
    except (OSError, http.client.HTTPException, ValueError):
        raise RuntimeError("Нет надёжного ответа VK. Проверьте результат вручную.") from None
    if not isinstance(data, dict):
        raise RuntimeError("Неожиданный формат ответа VK")
    return data


def vk(method, **params):
    params.update(access_token=os.environ["VK_TOKEN"].strip(), v="5.199")
    req = Request("https://api.vk.com/method/" + method, urlencode(params).encode())
    for attempt in range(3):
        time.sleep(0.35)
        data = request(req)
        if "error" not in data:
            return data["response"]
        err = data["error"]
        code = int(err["error_code"])
        if code != 6 or attempt == 2:
            raise VkError(code, err.get("error_msg", "Ошибка API"))
        time.sleep(5 * (attempt + 1))


def groups(path):
    return parse_groups(path.read_text(encoding="utf-8-sig"))


def parse_groups(content):
    keys = {}
    for number, line in enumerate(content.splitlines(), 1):
        key = line.partition("#")[0].strip().lower()
        if not key:
            continue
        key = re.sub(r"^(?:https?://)?(?:(?:m|www)\.)?vk\.(?:com|ru)/", "", key)
        key = key.partition("?")[0].rstrip("/")
        key = re.sub(r"^(?:public|club|event|-)(?=[0-9]+$)", "", key)
        if not re.fullmatch(r"[a-z0-9_][a-z0-9_.]{0,99}", key):
            raise ValueError(f"Группы, строка {number}: неверный адрес")
        if key.isdigit():
            if not int(key):
                raise ValueError(f"Группы, строка {number}: нулевой ID")
            key = str(int(key))
        keys[key] = None
    if not keys:
        raise ValueError("Список сообществ пуст")
    return list(keys)


def image(path):
    if path is None:
        return None
    with path.open("rb") as file:
        raw = file.read(10 * 1024**2 + 1)
    if len(raw) > 10 * 1024**2:
        raise ValueError("Файл больше 10 МБ")
    for magic, kind in [(b"\xff\xd8\xff", "jpeg"), (b"\x89PNG\r\n\x1a\n", "png"),
                        (b"GIF87a", "gif"), (b"GIF89a", "gif")]:
        if raw.startswith(magic):
            return kind, raw
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return "webp", raw
    raise ValueError("Нужен JPEG, PNG, GIF или WebP")


def upload(gid, photo):
    kind, raw = photo
    url = vk("photos.getWallUploadServer", group_id=gid)["upload_url"]
    if urlsplit(url).scheme != "https":
        raise RuntimeError("VK не предоставил HTTPS для загрузки")
    boundary = uuid.uuid4().hex
    header = (f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; '
              f'filename="image.{kind}"\r\nContent-Type: image/{kind}\r\n\r\n')
    body = header.encode() + raw + f"\r\n--{boundary}--\r\n".encode()
    data = request(Request(url, body, {"Content-Type": f"multipart/form-data; boundary={boundary}"}))
    if not data.get("photo") or data["photo"] == "[]":
        raise RuntimeError("VK не принял фото")
    saved = vk("photos.saveWallPhoto", group_id=gid, photo=data["photo"],
               server=data["server"], hash=data["hash"])[0]
    return f"photo{saved['owner_id']}_{saved['id']}"


def resolve(key):
    result = vk("groups.getById", group_id=key)
    if isinstance(result, dict) and "groups" in result:
        result = result["groups"]
    if isinstance(result, list):
        if not result:
            raise VkError(100, "Сообщество не найдено")
        result = result[0]
    return int(result["id"]), result["name"]


def send(gid, text, photo, allow_personal):
    params = dict(owner_id=-gid, message=text, from_group=1)
    if photo:
        params["attachments"] = upload(gid, photo)
    try:
        return "сообщество", int(vk("wall.post", **params)["post_id"])
    except VkError as exc:
        if exc.code != 214 or not allow_personal:
            raise
    params["from_group"] = 0
    return "личный аккаунт", int(vk("wall.post", **params)["post_id"])


def run(args, keys, text, photo, db):
    seen = set()
    errors = sent = skipped = attempts = 0
    digest = hashlib.sha256(text.encode() + b"\0" + (photo[1] if photo else b"")).hexdigest()
    if args.publish:
        db.execute("""CREATE TABLE IF NOT EXISTS posts
            (gid INTEGER, digest TEXT, status TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP,
             PRIMARY KEY (gid, digest))""")
    for key in keys:
        if attempts >= args.max_posts:
            print("Достигнут лимит попыток")
            break
        reserved = False
        try:
            gid, name = resolve(key)
            print(f"{name} · https://vk.com/club{gid}")
            if gid in seen:
                skipped += 1
                continue
            seen.add(gid)
            if not args.publish:
                continue
            pair = (gid, digest)
            # Фиксируем попытку до отправки на случай обрыва связи.
            with db:
                reserved = db.execute("INSERT OR IGNORE INTO posts(gid,digest,status) "
                                      "VALUES (?, ?, 'pending')", pair).rowcount == 1
            if not reserved:
                print("Уже отправлено или ожидает ручной проверки")
                skipped += 1
                continue
            if attempts:
                time.sleep(random.uniform(args.delay_min, args.delay_max))
            attempts += 1
            mode, pid = send(gid, text, photo, args.allow_personal)
            status = f"{mode} · https://vk.com/wall-{gid}_{pid}"
            with db:
                db.execute("UPDATE posts SET status=? WHERE gid=? AND digest=?", (status, *pair))
            print(status)
            sent += 1
        except VkError as exc:
            if reserved:
                with db:
                    db.execute("DELETE FROM posts WHERE gid=? AND digest=?", pair)
            print(key, exc, file=sys.stderr)
            errors += 1
            if exc.code in STOP:
                print("Остановлено по ответу VK")
                break
    print(f"Уникальных групп {len(seen)}, отправлено {sent}, пропущено {skipped}, ошибок {errors}")
    return int(bool(errors))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("groups_file", nargs="?", type=Path, default=Path("groups.txt"))
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="проверить группы через VK")
    mode.add_argument("--publish", action="store_true", help="отправить записи")
    p.add_argument("--allow-personal", action="store_true", help="при 214 разрешить отправку от себя")
    p.add_argument("--text-file", type=Path, default=Path("post.txt"))
    pic = p.add_mutually_exclusive_group()
    pic.add_argument("--image", type=Path)
    pic.add_argument("--no-image", action="store_true")
    p.add_argument("--delay-min", type=float, default=8)
    p.add_argument("--delay-max", type=float, default=15)
    p.add_argument("--max-posts", type=int, default=35)
    args = p.parse_args(argv)
    if not 3 <= args.delay_min <= args.delay_max or not math.isfinite(args.delay_max):
        p.error("Паузы должны быть конечными, 3 ≤ минимум ≤ максимум")
    if not 1 <= args.max_posts <= 45:
        p.error("Лимит от 1 до 45")
    keys = groups(args.groups_file)
    text = args.text_file.read_text(encoding="utf-8-sig").strip()
    if not 1 <= len(text) <= 15800:
        p.error("Текст должен содержать от 1 до 15 800 символов")
    path = args.image or (ROOT / "image.jpg" if (ROOT / "image.jpg").is_file() else None)
    photo = image(None if args.no_image else path)
    print(f"{text}\n\nФото: {path if photo else 'нет'} · лимит попыток: {args.max_posts}")
    if not (args.check or args.publish):
        print("Предпросмотр без отправки:", ", ".join(keys))
        return 0
    if not os.getenv("VK_TOKEN", "").strip():
        p.error("Задайте VK_TOKEN")
    if args.publish and (text.startswith("[ДЕМО]") or "[ДЕМО]" in args.groups_file.read_text(encoding="utf-8-sig")):
        p.error("Для публикации замените демонстрационные данные")
    if args.publish and "[ваш телефон]" in text.lower():
        p.error("Замените шаблон телефона в объявлении")
    db = sqlite3.connect(ROOT / "history.sqlite" if args.publish else ":memory:")
    try:
        return run(args, keys, text, photo, db)
    finally:
        db.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Прервано. Проверьте последнюю попытку в истории.")
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        sys.exit(f"Остановка: {exc}")
    except (KeyError, IndexError, TypeError, AttributeError):
        sys.exit("Неожиданный ответ VK. Проверьте последнюю попытку вручную.")
