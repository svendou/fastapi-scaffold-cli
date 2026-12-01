"""第三方服务适配器：一个外部服务一个文件。

统一使用注入的共享 httpx.AsyncClient；把外部异常转换为 IntegrationError，不向上层泄露 httpx 异常。
"""
