"""Cloudflare R2 state.json 同期クライアント"""
import json
import os

import boto3
from botocore.exceptions import ClientError

_STATE_KEY = "state.json"


class R2Client:
    def __init__(self, account_id: str, access_key: str, secret_key: str, bucket: str):
        self._bucket = bucket
        self._s3 = boto3.client(
            "s3",
            endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name="auto",
        )

    def download_state(self) -> set[str]:
        """R2からstate.jsonを取得してハッシュセットを返す。未存在時は空セット。"""
        try:
            resp = self._s3.get_object(Bucket=self._bucket, Key=_STATE_KEY)
            data = json.loads(resp["Body"].read())
            return set(data.get("processed_hashes", []))
        except ClientError as e:
            if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
                return set()
            raise

    def upload_state(self, hashes: set[str]) -> None:
        """ハッシュセットをstate.jsonとしてR2にアップロード。"""
        body = json.dumps(
            {"processed_hashes": sorted(hashes)}, ensure_ascii=False, indent=2
        ).encode()
        self._s3.put_object(Bucket=self._bucket, Key=_STATE_KEY, Body=body)


def load_r2_client() -> R2Client | None:
    """環境変数が揃っていればR2Clientを返す。未設定ならNone。"""
    account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
    access_key = os.getenv("R2_ACCESS_KEY_ID", "").strip()
    secret_key = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
    bucket = os.getenv("R2_BUCKET_NAME", "").strip()
    if all([account_id, access_key, secret_key, bucket]):
        return R2Client(account_id, access_key, secret_key, bucket)
    return None
