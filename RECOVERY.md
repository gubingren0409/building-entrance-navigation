# 稳定版本与接管

使用新目录克隆，不在有修改的工作树执行回滚。用 git fetch origin tag e9-baseline 获取标签，git rev-parse "e9-baseline^{}" 对照负责人公布的完整 SHA。确认一致后执行 git switch --detach e9-baseline，按 [README](README.md) 重新建环境、安装、检查 restore.py、运行回归及浏览器流程。若标签尚未发布，只使用负责人确认的提交号。旧 gh1-code-snapshot 不具备完整资源。禁止移动稳定标签或覆盖他人历史。

首次 PR 附提交号、操作系统、Python 和依赖版本、校验输出、53 案结果、补走及直达截图、失败清图与 git status。说明未覆盖项与恢复办法。请勿附上传原件、受限影像或私人路径。功能分支提交，关键规则由负责人审核，保留仓库管理和最终验收权。
