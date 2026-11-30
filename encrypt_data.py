#!/usr/bin/env python3
"""암훼리카노 비서실 — data.json을 AES-256-GCM으로 암호화해 data.enc.json을 만든다.

브라우저(WebCrypto)와 같은 사양으로 맞춰 두어, index.html/app.js가 같은 파일을
그대로 복호화할 수 있다.

    PBKDF2-HMAC-SHA256 (iterations = 300000, salt = 16바이트 랜덤)
      → 256-bit AES-GCM 키
    AES-256-GCM (iv = 12바이트 랜덤, tag = 128bit)
      → ct (암호문 + 인증 태그)

출력 형식 (data.enc.json):
    {"v":1,"alg":"AES-256-GCM","kdf":"PBKDF2-SHA256","iter":300000,
     "salt":"<b64>","iv":"<b64>","ct":"<b64>"}

비밀번호를 찾는 순서:
    1) --password 인자
    2) PICKLE_OFFICE_PASS 환경변수
    3) 같은 폴더의 .vault_key 파일 (한 줄, .gitignore에 등록되어 있음)

사용 예:
    python3 encrypt_data.py                 # .vault_key의 비밀번호로 암호화
    python3 encrypt_data.py --verify        # 암호화 후 다시 복호화해 원본과 비교
    PICKLE_OFFICE_PASS='...' python3 encrypt_data.py
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import sys
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

HERE = Path(__file__).resolve().parent
PLAIN = HERE / "data.json"
ENC = HERE / "data.enc.json"
KEYFILE = HERE / ".vault_key"

ITERATIONS = 300_000
SALT_BYTES = 16
IV_BYTES = 12


def b64e(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def b64d(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"))


def find_password(cli_password: str | None) -> str:
    if cli_password:
        return cli_password
    env = os.environ.get("PICKLE_OFFICE_PASS")
    if env:
        return env
    if KEYFILE.exists():
        value = KEYFILE.read_text(encoding="utf-8").strip()
        if value:
            return value
    sys.exit(
        "비밀번호를 찾지 못했어요. --password, PICKLE_OFFICE_PASS, "
        f"또는 {KEYFILE.name} 파일에 넣어 주세요."
    )


def derive_key(password: str, salt: bytes, iterations: int = ITERATIONS) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(password.encode("utf-8"))


def encrypt(plain_text: str, password: str) -> dict:
    salt = secrets.token_bytes(SALT_BYTES)
    iv = secrets.token_bytes(IV_BYTES)
    key = derive_key(password, salt)
    ct = AESGCM(key).encrypt(iv, plain_text.encode("utf-8"), None)
    return {
        "v": 1,
        "alg": "AES-256-GCM",
        "kdf": "PBKDF2-SHA256",
        "iter": ITERATIONS,
        "salt": b64e(salt),
        "iv": b64e(iv),
        "ct": b64e(ct),
    }


def decrypt(envelope: dict, password: str) -> str:
    key = derive_key(password, b64d(envelope["salt"]), int(envelope.get("iter", ITERATIONS)))
    plain = AESGCM(key).decrypt(b64d(envelope["iv"]), b64d(envelope["ct"]), None)
    return plain.decode("utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="data.json → data.enc.json (AES-256-GCM)")
    ap.add_argument("--password", help="비밀번호 (없으면 .vault_key / 환경변수)")
    ap.add_argument("--in", dest="src", default=str(PLAIN), help="평문 파일 (기본 data.json)")
    ap.add_argument("--out", dest="dst", default=str(ENC), help="암호문 파일 (기본 data.enc.json)")
    ap.add_argument("--verify", action="store_true", help="암호화 뒤 다시 풀어 원본과 같은지 확인")
    args = ap.parse_args()

    src = Path(args.src)
    dst = Path(args.dst)
    if not src.exists():
        sys.exit(f"평문 파일이 없어요: {src}")

    plain_text = src.read_text(encoding="utf-8")
    # JSON인지 한 번 확인 (깨진 파일을 암호화해 배포하지 않도록)
    json.loads(plain_text)

    password = find_password(args.password)
    envelope = encrypt(plain_text, password)
    dst.write_text(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.verify:
        back = json.loads(decrypt(json.loads(dst.read_text(encoding="utf-8")), password))
        if back != json.loads(plain_text):
            sys.exit("검증 실패: 복호화 결과가 원본과 달라요.")
        print("검증 OK — 복호화 결과가 data.json과 같아요.")

    size = dst.stat().st_size
    print(f"암호화 완료: {dst.name} ({size:,} bytes, PBKDF2 {ITERATIONS:,}회, salt/iv 새로 생성)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
