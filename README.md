# 付前核查 · FuqianHecha

面向大学生兼职、租房场景的规则式转账风险核查助手。工行杯拟参赛方向：金融安全服务。

## 当前阶段

当前规则版已完成透明规则分析器、已审核资料引用、204 条合成开发案例评测、网页输入与结果展示，以及 Docker 部署准备。网页可选用语言模型理解付款条件、提出追问，并在用户补答后更新报告。规则核查和模型回放可在本地运行。
第一版面向香港交易场景，支持中文。港澳台是参赛区域，不代表知识库能覆盖澳门、台湾或内地规则。

## 阅读顺序

1. [项目方案](docs/PROJECT_PLAN.md)
2. [资料与数据说明](docs/DATA_GUIDE.md)
3. [来源与知识摘要](knowledge/sources.json)
4. [开发案例](data/dev_cases.json)
5. [评测方案](docs/EVALUATION.md)
6. [部署准备](docs/DEPLOYMENT.md)

保留评测集保存在本机的 `data/holdout_cases.json`，已被 Git 忽略，不随公开仓库发布，也不用于日常调参。公开仓库中的 204 条开发案例均为合成，包含 96 个新增故事原型的配对表达；没有真实用户或警方定案标签。开发集匹配结果不能代表真实场景准确率。

## 路线

- 第一步：需求范围已拟定，老师完整要求待补充。
- 第二步：完成 204 条合成开发案例，需人工复核标签并建立独立真实案例评测。
- 第三步：文字输入基础程序与结构化输出。
- 第四步：已审核资料加载、规则与来源的预设映射、证据引用；网页支持一轮 AI 追问和补答，报告展示原文证据、AI 待核实线索和同输入下的规则状态。
- 第五步：网页界面已完成；截图识别留待后续。
- 后续：复核独立案例，对比规则与模型辅助的表现，并评估动态检索。
- 持续：整理代码、演示和参赛材料。

## 参赛材料版本

`output/pdf/PaySentinal_ICBCCup_Submission.pdf` 是 2026-10-11 制作的历史提案，其中测试数量为当时快照，不代表当前仓库。当前规则版不包含网页测试；现存测试以 `python3 -m unittest discover -s tests -q` 的结果为准。

## 本地运行

```bash
python3 -m fuqianhecha.web
```

然后打开 `http://127.0.0.1:8000`。规则核查和模型回放可直接运行。

现场步骤、实时模型配置和对照评测见 [现场演示](docs/LIVE_DEMO.md)。

## Render 在线部署

[部署到 Render 免费版](https://render.com/deploy?repo=https://github.com/okra-creater/FuqianHecha)。公开版可直接使用规则核查和模型实测回放。详细配置见 [部署准备](docs/DEPLOYMENT.md)。

## Docker 运行

```bash
docker compose up --build
```

详细说明见 [部署准备](docs/DEPLOYMENT.md)。不得复用或复制旧作业的密钥到版本库，`.env` 必须始终保持在 `.gitignore` 中。
