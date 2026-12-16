# 门径 · 建筑入口定位与步行导航

课程内部维护版本。当前为分离资源的代码仓库。单独克隆不能启动。负责人尚未批准对外提供资源，协作者先确认可用时间、接管意愿和资源获取权限。不要使用其他数据冒充冻结输入。

## 安装与首次启动

使用 Python 3.12，验证平台为 Windows。先从干净克隆根目录运行。PowerShell 激活命令如受限，可直接用 .venv/Scripts/python.exe 替代后续的 python。Linux 使用 source .venv/bin/activate。

```text
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r demo/engine/requirements.txt
python -B restore.py ../local-resources.zip
python -B restore.py
python -B -X utf8 demo/start.py --quiet
```

local-resources.zip 仅由负责人核准后另行提供。校验器仅按 [35 项清单](resources.json) 恢复原路径，拒绝覆盖不匹配文件，另核验原 manifest 的 28 项。缺包时停在此处并提交缺口。支持预下载匹配平台的 wheel 后离线安装。无需模型、影像、在线 OSRM 或历史工程。访问 http://127.0.0.1:8899 ，Ctrl+C 停止。Windows 激活环境后可运行 start.cmd 自动打开浏览器。仅限本机，上传和结果保存在 demo/sessions。冻结程序会尝试读取 demo/local 和仓库父目录 D0_R1_20261215/out 的配套图像，独立部署请选择无此目录的位置。

## 验证与使用

在 demo/engine 运行 `python -B run_all_tests.py ../../baseline_run`，应有 53 案和 214 组断言。每次用新目录，不要加 -O。Windows 原版本另可运行 `python -B run_all_tests.py ../../baseline_run_strict --strict`。跨平台仅测试比较器容许限定字段的浮点差。replay_r1.py 的 158 条复算另需包外 R1 的 frozen_hashes.json 和 formal/batch/cases，当前不随仓库提供。旧 bind、build_contract、地图重建脚本涉及历史输入，启动不调用其重建命令。

浏览器在 U5 北侧 C1 查找入口再比较直达，核对补走约 102.23 米、直达约 60.88 米。D1 使用登记门，C1 人工隐藏入口标签并保留台阶，C2 移除直接通路。核查访客及避台阶拒绝，U4 原导航无路且仅有候选区域。上传同名有效框、空数组、反序框和有效框，核对来源 EXTERNAL_UNVERIFIED、文件摘要及失败清图。单图不超过 1 MiB。切勿把道路接近点称作到门。所有历史框和模拟控制均为开发样例。

[接管流程](TAKEOVER.md) · [首次 PR 与恢复](RECOVERY.md) · [来源与限制](NOTICE.md) · [文件合同](demo/engine/CV_HANDOFF/README_FOR_CV.md)

