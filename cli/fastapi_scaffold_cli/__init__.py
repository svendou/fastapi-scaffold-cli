"""fastapi-scaffold 命令行工具：从内置模板生成 FastAPI 大型项目，并在项目内生成业务模块。

职责：
    main.py              命令行入口（argparse，无第三方依赖，便于打包成单文件可执行程序）
                         子命令：new / add-module / info
    generator.py         new：复制模板、替换项目名/端口、生成 .env 随机密钥、初始化 git
    module_generator.py  add-module：由 items 样板渲染业务模块，并注册到路由 / UoW / 依赖 / 模型表
    template_files.py    模板文件清单（构建钩子与运行时共用）
    template/            构建时由 hatch_build.py / PyInstaller 注入的模板，源码仓库中不存在
"""

__version__ = "0.2.0"
