"""Общие настройки Yandex Cloud для двух разных протоколов чата."""

from .base import Adapter


class YandexAdapter(Adapter):
    def __init__(self, api_key, folder_id, base_url, iam, transport, timeout):
        super().__init__(transport, timeout)
        self.api_key = api_key
        self.folder_id = folder_id
        self.base_url = base_url.rstrip("/")
        self.iam = iam

    def _model_uri(self, model_id: str) -> str:
        return model_id if model_id.startswith("gpt://") else f"gpt://{self.folder_id}/{model_id}"

    def _headers(self, folder_header):
        scheme = "Bearer" if self.iam else "Api-Key"
        return {
            "Authorization": f"{scheme} {self.api_key}",
            "Content-Type": "application/json",
            folder_header: self.folder_id,
        }
