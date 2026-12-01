"""配置与日志。

    settings.py  分层配置（config.toml → .env → 环境变量），get_settings() 获取单例
    logging.py   loguru 日志初始化，接管标准库 logging，注入 request_id
本包不得依赖 api / application / infra。
"""
