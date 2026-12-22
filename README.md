# 门径 · 建筑入口定位与步行导航

从建筑附近走到入口外侧。运行本地交互地图，回放 OSRM 步行导航，再用有向步行网络求解到候选门外的剩余路线。出发前可比较同图接续与直达。固定场景、示例、路网和测试随仓库提供。无需另配地图服务、影像、模型、GPU 或历史工程。

## 快速启动

使用有仓库权限的账号和 64 位 Python 3.12。先确认 `python --version` 显示 3.12。下列命令拉取包含最终模型和配套影像的分支。

```powershell
git clone https://github.com/gubingren0409/building-entrance-navigation.git
cd building-entrance-navigation
python setup_demo.py
.\start.cmd
```

首次安装需要联网。安装脚本校验运行资源，在 `.venv` 安装导航依赖，在 `demo/local/yolo-env` 安装 CPU 推理依赖，并自动核对 U4 和 U5 的推理结果。已安装 uv 时优先使用 uv，否则使用 pip。无需另下模型、航片或训练集。旧版模型和训练环境不在安装范围内。

以后 Windows 双击 `start.cmd` 即可。Linux 和 macOS 使用 `.venv/bin/python -B demo/start.py`。默认打开 http://127.0.0.1:8899/lamont ，停止用 Ctrl+C。端口占用加 `--port 8900`，无需自动打开浏览器加 `--quiet`。

只需导航、训练图展示和 Colab 结果回放时，也可用 Python 3.12 建立 `.venv`，在其中执行 `python -m pip install -r requirements.txt`，然后运行 `python demo/start.py`。这条轻量安装路径不会启用本机 YOLO 推理。

## 课堂演示

从拉蒙特图书馆西侧出发。首屏明确使用真实预测回放。选择仅看原导航，再选实时 YOLO 默认 0.25（未检出）和探索 0.10（两框）。切换航片查看框，关闭航片比较橙色补走和绿色直达。回放模式无需模型等待，所有后段路线均重新求解。入口对照可假设 A、B 均可用，比较不同起点的有向距离。建筑要求持证，未确认现场通行。

影像检测框经仿射转换，结合建筑外墙、道路方向与障碍推断候选，再在本地有向图求解。OSRM 原导航来自离线响应。切换质心会保留接驳冲突。单次低阈值正例不能代表独立测试效果。实时推理未就绪时检查 Python 版本并重跑安装脚本，演示可选择回放。详见[操作稿](DEMO_GUIDE.md)及[实验摘要](EXPERIMENT_SUMMARY.md)。

### 切换至怀德纳和霍顿

1. 选择 U5 北侧、C1、持证且可走台阶。首屏为人工示例框，未使用 YOLO。原导航来自 OSRM 冻结回放，补走实时求解。点出发前对比，比较同图接续和直接到门外的距离。
2. 切换到最终版本机推理，等待本机加载权重。缓存预测只读已保存结果。U5、U4 在当前阈值均未检出。U4 原导航无路是另一个独立结果。训练精选只说明模型拟合了部分训练区域。
3. 返回 U5，点人工框选入口，主动在北侧台阶与外墙交界拖框并确认。也可载入预置示例，该操作仍标为人工示例。查看路线和详情。切回本机推理清除辅助路线，重置恢复人工示例。
4. 只演示持证、可走台阶、室外接近，未核实入馆。人工辅助成功不能作为自动检测成功。外部 JSON 来源始终未核验。模型不可用时检查安装，执行失败不计作未检出。

## 最终版 YOLO11n 演示

在 U5 页面重置会进入 U5 **人工示例框**。地图显示入口区域、原导航和补走路线。打开 **结果详情** 查看航片人工示例的来源。接近点和补走路线由导航引擎计算，点击 **对比从起点直达** 可切换路线。

在 **导航模式** 中选择 **最终版 · Colab 结果** 或 **最终版 · 本机推理** 查看真实模型结果。两张导航航片均未检出入口，系统会清空补走路线。点击 **查看训练结果** 查看 3 张训练集精选，切换 **叠加对比** 或 **完整验证集** 核对预测和标注。详见[训练结果、数据安装及复现](cv/final/README.md)。

## 其他演示模式

1. 选择 U5 北侧 C1 和历史模拟框回放，先观察蓝色原导航终点。点“查找入口，继续步行”，再选“出发前对比”。切换西侧和东侧可重新规划。
2. D1 使用登记门，C1 人工隐藏入口语义并保留台阶，C2 移除直接通路。切换普通访客或避台阶，观察限制。U4 为地图缺门样本，冻结原导航无路与仅有候选区域是两个独立结论。
3. 导航模式选择导入外部 JSON，选 [U5 示例](demo/engine/CV_HANDOFF/example_bbox.json)，再换[未检出](demo/engine/CV_HANDOFF/example_empty.json)。核对实际摘要、EXTERNAL_UNVERIFIED 和结果清除。单图文件上限 1 MiB，推荐同原图的 entrance_region 框，详见[输入合同](demo/engine/CV_HANDOFF/README_FOR_CV.md)。

4. 安装本地 CV 数据包后，选择“本地 CV · 航片匹配”即可在新航片上实时推理，点击“查看俯瞰图”核对结果。也可在 Colab 微调 YOLO11n 后导入其预测。详见 [CV 演示、标注和训练](cv/README.md)。

另保留 YOLO11n v1 和 v2 供对照。U4/U5 是开发样本，三个版本在这两处都未找到可接入路网的目标。历史框、位移和接网控制均不计作真实模型成果。仅演示持证、能走台阶、到室外，未核实现场通行或入馆资格。历史原始俯瞰图不随库提供，获准后仅在 demo/local/PAIRED_EVIDENCE 放置摘要匹配的历史 PNG。随库的 MassGIS 导航航片放在 demo/local/massgis。上传留在 demo/sessions，请勿提交。

## 校验和接管

```powershell
.\.venv\Scripts\python.exe -B restore.py
.\.venv\Scripts\python.exe -B demo\engine\CV_HANDOFF\validate_prediction.py demo\engine\CV_HANDOFF\example_bbox.json
Set-Location demo\engine
..\..\.venv\Scripts\python.exe -B run_all_tests.py ../../baseline_run
Set-Location ..\..
```

restore.py 核对随库地图和 16 个最终版 CV 文件。测试每次使用新目录，预期 53 案 214 组断言。不要用 -O。可另用新目录加 --strict 比较同平台精确值。158 条 R1 历史严格重放依赖包外基准及原始地图摘要，不属于本版本自包含测试。历史构建脚本不参与启动，避免在日常工作树重新生成冻结数据。

[Agent 上手](AGENTS.md) · [交接要求](TAKEOVER.md) · [回退与验收](RECOVERY.md) · [数据与第三方说明](NOTICE.md)

地图 © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，数据库按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。
