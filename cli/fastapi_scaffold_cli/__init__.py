"""fastapi-scaffold 命令行工具：从内置模板生成 FastAPI 大型项目，并在项目内增删业务模块。

职责：
    main.py              命令行入口（argparse，无第三方依赖，便于打包成单文件可执行程序）
                         子命令：new / add / remove / skills / update / info；不带参数时列出全部命令
    generator.py         new：复制模板、替换项目名/端口、生成 .env 随机密钥、初始化 git
    module_generator.py  add：由 items 样板渲染业务模块，并注册到路由 / UoW / 依赖 / 模型表
    module_remover.py    remove：删除 add 生成的模块文件，并撤销上述注册（与 add 对称）
    updater.py           update：从 GitHub Release 下载新版本，校验 SHA-256 后替换自身
    template_files.py    模板文件清单（构建钩子与运行时共用）
    template/            构建时由 hatch_build.py / PyInstaller 注入的模板，源码仓库中不存在
"""

__version__ = "0.2.7"
