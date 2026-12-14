# CycleTwin · P0-01 只读盘点

在解压目录内执行。Linux、Python 3.12.14 实测。入口仅用标准库，测试环境单独安装。

```sh
python -m venv .venv
.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements-test.txt
.venv/bin/python inventory.py
.venv/bin/python -m pytest -q -ra
```

默认从当前目录的 assets 读取，也可传 --root 指向已有、可信的本地目录。无需移动、上传或新建研究数据。只检查 根目录/{real,synthetic,unknown}/类别/ 下直接存放的常规文件，按扩展名计数。类别见 inventory.py 的 CATEGORIES。来源由目录声明，不验证真实性，无法确定应归 unknown。未按此结构存放、嵌套文件和文件链接不计。脚本不打开内容、不加载权重、不输出路径或配置值。

missing 表示目录未见，0 表示目录存在但无匹配文件。目录链接或非目录返回 invalid_or_link，访问失败返回 unreadable，二者退出 1。正常完成含缺失退出 0，仅表示检查完成。工具字段仅表示 PATH 可见。

## 2026-12-14 UTC 交接与变更清单

全部为新增文件。inventory.py 是入口，tests/test_inventory.py 使用临时占位文件，requirements-test.txt 固定 pytest，.gitignore 排除常见本地产物。本 README 说明复核步骤，inventory.md 记录盘点与教师待确认项，preflight.txt 是初始化前 工作区 实测，verification.txt 是工程内安装、依赖版本、入口与测试输出（公开版已移除内部目录信息）。pip 禁用不可写缓存，安装成功。虚拟环境及缓存不入包。

- 已实现并运行：本地只读盘点。pytest 通过 3，失败 0，跳过 0。
- 仅临时文件验证：缺失不创建、来源隔离、拒绝目录链接。无科研合成预实验或独立实测验证。
- 未实现：采集处理、训练、几何、仿真、接口和后续任务。黄金测试及 CI 未配置、未保护、未运行。
- 外部缺口：原始资产、许可、排期与教师审查。P0-01 止于交接，不能据此认定 P0 或 G1-H 通过。
