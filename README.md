# OpenTutor 讲解课堂

把 PPT、PDF 或一个问题变成能听、能打断、能动手练习的课堂。在 Windows 上运行，用自己的 AI 订阅或本地模型。

[下载 Windows 版](https://github.com/wuxuanren2008-ux/OpenTutor/releases/latest) · [使用说明](使用说明.md) · [English](docs/README.en.md) · [从源码运行](CONTRIBUTING.md) · [隐私说明](SECURITY.md)

![OpenTutor 演示课。左边是课程目录，中间逐句展示板书，右边演算冒泡排序的每一步](docs/class.png)

## 先听一节，再决定是否连接

1. 在 [Releases](https://github.com/wuxuanren2008-ux/OpenTutor/releases) 下载 `OpenTutor-2.1.0-Windows-x64.zip`。完整解压到可写文件夹，双击 `OpenTutor.exe`。推荐使用 Windows 11 和 Edge 或 Chrome。
2. 主页显示「未连接 AI」。打开「冒泡排序」示范课，想一想最右边的 1 能不能一趟到头，再点「实验」逐步验证。试听和实验无需登录。
3. 要生成自己的课，输入主题或拖入课件，选择「连接 AI」。授权后回到首页，点「生成课堂」。默认按知识点讲解，也可选择「逐页讲解」，每页生成一节。

| 试试这样学 | 在课堂里操作 |
| --- | --- |
| 对照课件听讲 | 混合选择多份材料和页码，点「原页」查看对应内容 |
| 卡在某句话 | 暂停播放，圈选板书中的词句，举手提问 |
| 看懂了还不确定 | 做小测或切到「我来讲」，用自己的话复述并获取点评 |
| 想看参数有什么影响 | 打开 13 个学科的 81 个互动实验，拖动参数观察变化 |
| 想离线复习 | 导出 Markdown 笔记或带配音的单文件 HTML，保留板书、测验和实验 |

<details>
<summary>查看首页和互动实验</summary>

![未连接 AI 时的首页](docs/home.png)
![在课堂中运行冒泡排序实验](docs/inclass.png)

</details>

## 连接自己的 AI

首次启动不会自动调用本机订阅。只需安装想使用的那一种官方命令行工具，点「检查本机登录」。未登录时按提示跳转到系统浏览器，完成官方登录后回到应用，确认模型并点「授权并使用」。已有登录可以直接确认。OpenTutor 不要求你交出登录密码、Cookie 或令牌。

| 接入方式 | 需要准备 | 课堂能力 |
| --- | --- | --- |
| ChatGPT | [Codex CLI](https://developers.openai.com/codex/cli/) 和可用的 ChatGPT 账号 | 跟随本机模型，可选附上原页图 |
| Google Antigravity | [Antigravity CLI](https://antigravity.google/docs/install/) 和可用的 Google 账号 | 选择 CLI 返回的模型，讲解所选文字，显示相应模型组的额度 |
| 本机 Ollama | 自行启动模型，填写已安装的模型名 | 使用本机回环地址 |
| Magpie 或兼容 API | 自行选择网关或服务地址 | 适用相应服务的用量和计费规则 |

![在本机确认订阅，选择讲课模型](docs/ready.png)

**订阅生成需要联网。** 主题、所选内容、可选附图和问答所需上下文会发送给所选服务。新课、提问和点评可能消耗额度。回放、小测、实验与本机配音无需调用讲课模型。不会自动切换到付费 API。断开连接只影响 OpenTutor，官方工具的登录保持不变。

## 文件和运行环境

- 支持 PDF、PPTX、PPT、DOCX、DOC、文本、PNG、JPEG 和 WebP。PPTX 可直接读取文字和讲者备注。PPTX 原页预览及旧式 PPT、DOC 需要 [LibreOffice](https://www.libreoffice.org/download/download-libreoffice/)。
- 扫描件使用 Windows OCR。语音依赖本机语音和语言包。模型生成内容、公式和 OCR 结果都可能有误，请核对原页。
- 便携版已包含运行所需前端和 Python 组件。课程、进度和应用选择位于程序旁的 `data/`。分享软件请使用原始发行包，分享课堂前请检查导出内容。

## 项目和许可

本项目延续原 OpenTutor 的 [MIT 许可](LICENSE)。互动实验、公式、圈选与语音分句采用 [DSH-Grind](https://github.com/SenmuuuuW/dsh-grind/tree/19899649ffbdd9bc1f165e1723f4f9cca903969b) 的 MIT 代码。经典工作台的部分教学流程受 Sia 启发。OpenTutor 是独立社区项目，与上述项目及服务商没有官方隶属关系。

详见[第三方许可说明](NOTICE.md)。欢迎使用自制示例提交可复现的问题和改进，避免公开上传个人课件、账号信息或整个数据目录。
