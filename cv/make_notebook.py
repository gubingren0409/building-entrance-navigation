"""Build a self-contained Colab notebook from the same Python sources used locally."""
import json
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
index = json.loads((here.parent / "demo/engine/CV_HANDOFF/massgis.json").read_bytes())
cells = []
v2 = "--v2" in sys.argv


def cell(source, kind="code"):
    item = dict(cell_type=kind, metadata={}, source=source.strip().splitlines(keepends=True))
    if kind == "code":
        item.update(execution_count=None, outputs=[])
    cells.append(item)


cell("""
# 门径 · 从航片识别人行入口区域
切换到 GPU 运行时，按顺序执行。第二步同时选两个 ZIP 文件。

1. 在 Roboflow 标注好单类 `entrance_region`，导出 YOLOv8 Object Detection ZIP，保留预分配的 train 和 valid。
2. 另一个文件是单独提供的 `navigation.zip`，含 U4、U5 原始推理图和索引。不要把这两张图放进训练集。
3. 训练结束后下载结果包并解压，网页选 U5 或 U4，选择“导入外部 JSON”，导入对应的 `U5.json` 或 `U4.json`。`*.raw.json` 用于复核。

影像来自 MassGIS (Bureau of Geographic Information), Commonwealth of Massachusetts EOTSS。两处校园样本用于演示。模型精度需要另行验证。
""", "markdown")
cell('%pip -q install "ultralytics>=8.3,<9" pyyaml pillow')
cell((here / "train.py").read_text(encoding="utf8"))
cell((here / "predict.py").read_text(encoding="utf8").split('if __name__ == "__main__":')[0])
cell("""
from google.colab import files
from tempfile import mkdtemp
work = Path(mkdtemp(prefix="entrance-"))
uploads = files.upload()
if len(uploads) != 2:
    raise ValueError("请同时选择 Roboflow 导出 ZIP 和 navigation.zip")
archives = {}
for i, content in enumerate(uploads.values()):
    path = work / f"upload-{i}.zip"
    path.write_bytes(content)
    with zipfile.ZipFile(path) as z:
        key = "nav" if "index.json" in z.namelist() else "data"
    archives[key] = path
if set(archives) != {"nav", "data"}:
    raise ValueError("缺少导航包或标注包")
nav = unpack(archives["nav"], work / "images")
catalog = """ + repr(index) + """
if json.loads((nav / "index.json").read_bytes()) != catalog:
    raise ValueError("导航图版本不匹配")
for binding in catalog.values():
    read_scene(nav, binding)
print("导航图校验通过")
""")
cell("""
# 基于 YOLO11n 预训练权重微调。重跑时使用新目录。
experiment = Path(mkdtemp(dir=work))
best = train(archives["data"], experiment / "run", epochs=50)
print(best)
""")
cell("""
# 只在两张未参与训练的演示图上推理。阈值调整属于开发实验。
export = Path(mkdtemp(dir=experiment))
predict(best, nav, catalog, export / "predictions", conf=0.25)
bundle = export / "entrance-results.zip"
with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as z:
    for file in [best, experiment / "run/training.json", best.parent.parent / "results.csv",
                 best.parent.parent / "args.yaml", *(export / "predictions").glob("*.json")]:
        if file.is_file():
            z.write(file, file.name)
print(bundle)
files.download(str(bundle))
""")
if v2:
    def revise(i, old, new):
        content = "".join(cells[i]["source"])
        assert old in content
        cells[i]["source"] = content.replace(old, new).splitlines(keepends=True)

    cells[0]["source"] = ["""# 门径 · 小样本实验 v2
在 GPU 运行时全部运行，上传原来的 **entrance-v1.zip**。从 YOLO11n 预训练权重重新训练。使用原始 960 像素图，冻结前 10 层，每批 4 张，最多 150 轮。保留原训练和验证划分。U4 和 U5 只用于开发推理。下载 entrance-results-v2.zip 后保留完整结果包。

航片来自 MassGIS (Bureau of Geographic Information), Commonwealth of Massachusetts EOTSS。"""]
    content = "".join(cells[4]["source"])
    revise(4, content[content.index("uploads ="):content.index("nav = unpack")], '''uploads = files.upload()
if len(uploads) != 1:
    raise ValueError("请选择原来的 entrance-v1.zip")
bundle = work / "input.zip"
bundle.write_bytes(next(iter(uploads.values())))
source = unpack(bundle, work / "source")
archives = dict(data=source/"entrances-all.zip", nav=source/"navigation.zip")
if sha(archives["data"]) != "3f1814a4613bce036249d18cf8ba5484a70bcb48e94f763823c34c1777b1214c":
    raise ValueError("训练集与第一版不一致")
''')
    revise(5, "epochs=50", "epochs=150, small_data=True")
    revise(6, "conf=0.25", "conf=0.25, imgsz=960")
    revise(6, "entrance-results.zip", "entrance-results-v2.zip")
    revise(6, 'best.parent.parent / "args.yaml",', '''best.parent.parent / "args.yaml",
                 *best.parent.parent.glob("val_batch*_pred.jpg"),
                 *best.parent.parent.glob("val_batch*_labels.jpg"),''')
nb = dict(nbformat=4, nbformat_minor=4,
          metadata=dict(accelerator="GPU", kernelspec=dict(name="python3", display_name="Python 3")),
          cells=cells)
(here / ("entrance-v2.ipynb" if v2 else "entrance_colab.ipynb")).write_text(
    json.dumps(nb, ensure_ascii=False, indent=1) + "\n", encoding="utf8")
