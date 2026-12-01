"""物品 HTTP 适配器。接入时按上游协议调整路径、认证和响应映射。"""

import httpx

from src.application.dto.items import ItemOut, ItemQuery
from src.application.errors import FeatureDisabledError, IntegrationError


class HttpItemReader:
    def __init__(self, client: httpx.AsyncClient, *, url: str | None = None) -> None:
        self.client = client
        self.url = url

    async def search(self, query: ItemQuery) -> ItemOut:
        if not self.url:
            raise FeatureDisabledError("物品上游未配置，请在服务依赖中设置上游地址")
        try:
            response = await self.client.get(self.url, params={"keyword": query.keyword})
            response.raise_for_status()
            return ItemOut.model_validate(response.json())
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
            raise IntegrationError("物品上游请求失败或响应格式无效") from exc
