# 门径 · 建筑入口定位与步行导航

从建筑附近走到入口外侧。运行本地交互地图，回放 OSRM 步行导航，再用有向步行网络求解到候选门外的剩余路线。出发前可比较同图接续与直达。固定场景、示例、路网和测试随仓库提供。无需另配地图服务、影像、模型、GPU 或历史工程。

## Windows 快速启动

在已有私有仓库访问权限的电脑上使用 Git 和 Python 3.12。PowerShell 执行以下命令。

```powershell
git clone https://github.com/gubingren0409/building-entrance-navigation.git
cd building-entrance-navigation
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r demo\engine\requirements.txt
.\.venv\Scripts\python.exe demo\start.py
```

以后可双击 start.cmd。默认浏览器打开 http://127.0.0.1:8899 ，停止用 Ctrl+C。端口占用加 --port 8900，无自动浏览器加 --quiet。Linux 可换用 .venv/bin/python 和正斜线。首次安装需要依赖源，日常使用仅需本机。

## 第一次演示

1. 默认 U5 北侧 C1，先观察蓝色原导航终点。点“查找入口，继续步行”，再选“出发前对比”。切换西侧和东侧可重新规划。
2. D1 使用登记门，C1 人工隐藏入口语义并保留台阶，C2 移除直接通路。切换普通访客或避台阶，观察限制。U4 为地图缺门样本，冻结原导航无路与仅有候选区域是两个独立结论。
3. 入口来源选择导入外部 JSON，选 [U5 示例](demo/engine/CV_HANDOFF/example_bbox.json)，再换[未检出](demo/engine/CV_HANDOFF/example_empty.json)。核对实际摘要、EXTERNAL_UNVERIFIED 和结果清除。单图文件上限 1 MiB，推荐同原图的 entrance_region 框，详见[输入合同](demo/engine/CV_HANDOFF/README_FOR_CV.md)。

真实 CV 联调待完成。U4/U5 是开发样本。历史框、位移和接网控制均不计作真实模型成果。仅演示持证、能走台阶、到室外，未核实现场通行或入馆资格。原始俯瞰图不随库提供，获准后仅在 demo/local/PAIRED_EVIDENCE 放置摘要匹配的 PNG。无图时保留矢量模式。上传留在 demo/sessions，请勿提交。

## 校验和接管

```powershell
.\.venv\Scripts\python.exe -B restore.py
.\.venv\Scripts\python.exe -B demo\engine\CV_HANDOFF\validate_prediction.py demo\engine\CV_HANDOFF\example_bbox.json
Set-Location demo\engine
..\..\.venv\Scripts\python.exe -B run_all_tests.py ../../baseline_run
Set-Location ..\..
```

restore.py 只核对随库资源。测试每次使用新目录，预期 53 案 214 组断言。不要用 -O。可另用新目录加 --strict 比较同平台精确值。158 条 R1 历史严格重放依赖包外基准及原始地图摘要，不属于本版本自包含测试。历史构建脚本不参与启动，避免在日常工作树重新生成冻结数据。

[Agent 上手](AGENTS.md) · [交接要求](TAKEOVER.md) · [回退与验收](RECOVERY.md) · [数据与第三方说明](NOTICE.md)

地图 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，数据库按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。
