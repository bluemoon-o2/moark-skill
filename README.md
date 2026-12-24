<p align="center">
  <img src="assets/moark-icon.png" alt="模力方舟（Gitee AI）" width="96">
</p>

<h1 align="center">Moark Skill</h1>

<p align="center">
  <a href="https://skills.sh/bluemoon-o2/moark-skill">
    <img src="https://img.shields.io/badge/skills.sh-moark-blue?style=flat-square" alt="skills.sh">
  </a>
</p>

一个面向 AI 助手的技能：通过一条命令操作模力方舟上的算力、JupyterLab、SSH、模型、数据、训练、工作流、令牌、用量、日志、订单与团队。

## 可用技能

### moark

操作模力方舟（moark.com）计算实例及其 JupyterLab。提及 `moark` / `模力方舟` / `/vm-.../lab` 链接，或需要查询、下单租卡、开关机（优先用 `moark stop`/`shutdown` 关机并保留磁盘约 36 小时，而非 `rm` 销毁清盘）、重启、销毁 GPU/CPU 实例，查看 SSH/Jupyter 入口，建立隧道，发布端口，自动生成 SSH 密码，运行代码或 shell 命令，上传下载文件，检查 `nvidia-smi` / `mx-smi` / `npu-smi`，查询 GPU 与价格，管理模型、数据集、微调任务、API 工作流、令牌、用量、日志、订单和组织团队时，使用本技能。用 moark CLI 取代临时拼 curl；实例内执行命令、查看日志和传输文件优先走 `moark ssh`，仅在无法配置 SSH 时回退到 `moark exec`/`jlab`。

**适用于：**

- "列出我的实例和 GPU 状态"
- "帮我租一张 RTX 5090 并等它就绪"
- "把这台机器开机，等它就绪后告诉我"
- "在实例里跑这个训练脚本，并保留日志"
- "把这个文件上传到实例的 /data 目录"
- "查看这个月的用量和订单"
- "列出团队、成员和配额"

**覆盖能力：**

- 算力实例、GPU/CPU 容器、下单租卡、余额与 GPU 价格
- 关机（释放算力、保留磁盘约 36h）优先于销毁（永久清盘）
- JupyterLab、SSH、隧道、端口与自动密码
- 容器内命令、持久终端、可恢复任务与文件传输
- 模型市场、数据集、微调任务与 API 工作流
- 令牌、用量、日志、订单与组织团队

## 安装

需要 Node.js 22.20 及以上。

```bash
# 添加到当前项目
npx skills add bluemoon-o2/moark-skill --skill moark -a opencode -y

# 或安装到用户目录，全局可用
npx skills add bluemoon-o2/moark-skill --skill moark -a opencode -g -y
```

也可以先预览：

```bash
npx skills add bluemoon-o2/moark-skill --list
```

## 使用

技能安装后，AI 助手会在匹配到相关任务时自动使用。可以直接说：

```
列出我的 moark 实例
```

```
启动 EXAMPLEINST0000001，等它就绪
```

```
关闭 EXAMPLEINST0000001（关机保留磁盘，不要销毁）
```

```
在实例的 JupyterLab 里运行 nvidia-smi
```

```
把 ./train.py 上传到 /data/train.py
```

完整命令与参数见 [技能 README](skills/moark/README.md)。

## 技能结构

```text
moark-skill/
├── .codex-plugin/plugin.json
├── skills/moark/
│   ├── SKILL.md          # 给 Agent 的指令与元数据
│   ├── README.md         # 完整命令参考
│   ├── scripts/          # CLI 与辅助脚本
│   ├── references/       # API 细节与契约基线
│   ├── tests/            # 离线测试
│   ├── install.sh
│   └── manifest.json
├── assets/
└── LICENSE
```

## 许可证

MIT — 见 [LICENSE](LICENSE)。

“模力方舟”“Gitee AI”及相关标识归其权利人所有；本项目仅用于标识其服务的平台。
