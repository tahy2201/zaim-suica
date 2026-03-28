"""Zaim API クライアント（OAuth 1.0a）"""
import webbrowser
from typing import Any

import requests
from requests_oauthlib import OAuth1, OAuth1Session

_REQUEST_TOKEN_URL = "https://api.zaim.net/v2/auth/request"
_AUTHORIZATION_URL = "https://auth.zaim.net/users/auth"
_ACCESS_TOKEN_URL = "https://api.zaim.net/v2/auth/access"
_API_BASE = "https://api.zaim.net/v2/home"


def auth_flow(consumer_key: str, consumer_secret: str) -> tuple[str, str]:
    """OAuth認証フローを実行してアクセストークンを返す"""
    oauth = OAuth1Session(
        consumer_key,
        client_secret=consumer_secret,
        callback_uri="oob",
    )
    oauth.fetch_request_token(_REQUEST_TOKEN_URL)
    auth_url = oauth.authorization_url(_AUTHORIZATION_URL)

    print(f"\n以下のURLをブラウザで開いてください：\n{auth_url}\n")
    webbrowser.open(auth_url)

    verifier = input("表示されたPINコードを入力してください: ").strip()

    oauth = OAuth1Session(
        consumer_key,
        client_secret=consumer_secret,
        resource_owner_key=oauth.token["oauth_token"],
        resource_owner_secret=oauth.token["oauth_token_secret"],
        verifier=verifier,
    )
    tokens = oauth.fetch_access_token(_ACCESS_TOKEN_URL)
    return tokens["oauth_token"], tokens["oauth_token_secret"]


class ZaimClient:
    def __init__(
        self,
        consumer_key: str,
        consumer_secret: str,
        access_token: str,
        access_token_secret: str,
    ):
        self._auth = OAuth1(
            consumer_key,
            client_secret=consumer_secret,
            resource_owner_key=access_token,
            resource_owner_secret=access_token_secret,
        )

    def _get(self, path: str, params: dict | None = None) -> dict:
        resp = requests.get(f"{_API_BASE}/{path}", params=params, auth=self._auth)
        resp.raise_for_status()
        return resp.json()

    def _post(self, path: str, data: dict) -> dict:
        resp = requests.post(f"{_API_BASE}/{path}", data=data, auth=self._auth)
        resp.raise_for_status()
        return resp.json()

    def list_categories(self) -> list[dict]:
        """支出カテゴリ一覧を返す"""
        data = self._get("category", {"mode": "payment"})
        return data.get("categories", [])

    def list_genres(self) -> list[dict]:
        """支出ジャンル（サブカテゴリ）一覧を返す"""
        data = self._get("genre", {"mode": "payment"})
        return data.get("genres", [])

    def list_accounts(self) -> list[dict]:
        """口座一覧を返す"""
        data = self._get("account")
        return data.get("accounts", [])

    def register_income(
        self,
        amount: int,
        date: str,
        category_id: int,
        to_account_id: int | None = None,
        comment: str = "",
    ) -> dict:
        """収入を登録してレスポンスを返す"""
        params: dict[str, Any] = {
            "mapping": 1,
            "amount": amount,
            "date": date,
            "category_id": category_id,
            "comment": comment,
        }
        if to_account_id is not None:
            params["to_account_id"] = to_account_id
        return self._post("money/income", params)

    def register_transfer(
        self,
        amount: int,
        date: str,
        from_account_id: int,
        to_account_id: int,
        comment: str = "",
    ) -> dict:
        """振替（口座間移動）を登録してレスポンスを返す"""
        return self._post("money/transfer", {
            "mapping": 1,
            "amount": amount,
            "date": date,
            "from_account_id": from_account_id,
            "to_account_id": to_account_id,
            "comment": comment,
        })

    def register_payment(
        self,
        amount: int,
        date: str,
        category_id: int,
        genre_id: int,
        from_account_id: int | None = None,
        name: str = "",
        place: str = "",
        comment: str = "",
    ) -> dict:
        """支出を登録してレスポンスを返す"""
        params: dict[str, Any] = {
            "mapping": 1,
            "amount": amount,
            "date": date,
            "category_id": category_id,
            "genre_id": genre_id,
            "name": name,
            "place": place,
            "comment": comment,
        }
        if from_account_id is not None:
            params["from_account_id"] = from_account_id

        return self._post("money/payment", params)
