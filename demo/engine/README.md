# 建筑入口导航 · E8-B-R1

在 demo/engine 下调用 `python main.py --prediction-file CV_HANDOFF/example_bbox.json` 或 `from main import run; run({"prediction_file":"CV_HANDOFF/example_bbox.json"})`。省略 provider 自动选择 file。D1 存在登记门时，auto 与文件冲突，须显式选择 predicted 且不附 door_id。显式 mock 与文件互斥。输入错误检查 result.json 的 decision.status，业务拒绝仍会正常写出结果。

历史回归默认使用语义比较，原严格模式运行 `python run_all_tests.py ../strict_new --strict`。

在此目录使用 Python 3.12，版本见 requirements.txt。无需 OSRM 服务或 GPU。

- 一键回放 `python run_demo.py`。查看 runs 中新目录下各案例 result.json。
- 单次 `python main.py --scene U5 --map-view C1 --provider file --prediction-file examples/external_prediction.json --entrance-source predicted --method A1 --start north --mode last_segment`。
- 出发前直接规划 `python main.py --mode direct_to_entrance`。完整登记图用 `--map-view D1`，强遮蔽用 `--map-view C2`。测试点可用 `--case across_0.3`。默认受控用户 permit_stairs，学校许可和台阶能力均为假设。仅 APPROACH_OUTSIDE。
- 校验 `python validate_external_prediction.py examples/external_prediction.json`，查看 [协作者说明](CV_HANDOFF/README_FOR_CV.md)。
- 自动化 `python run_all_tests.py`、`python run_batch_experiments.py`。全部重建 `python suite.py runs/new_experiment`，使用新输出目录，不要关闭断言。generate.py 从绑定场景重建模拟输入。
- CLI 不覆盖已有输出目录。U4 只有 north 冻结请求，返回 NoRoute。运行带文件的预测请明确传入 --entrance-source predicted。模型来源未经人工核验只能保留 EXTERNAL_UNVERIFIED。

地图 © OpenStreetMap contributors，[ODbL](https://www.openstreetmap.org/copyright)。全部路由仅用于受控验证，不能用于现场导航。
