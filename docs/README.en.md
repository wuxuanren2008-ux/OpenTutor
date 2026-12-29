# OpenTutor

Turn slides, PDFs or a topic into a narrated, interactive lesson. Pause to ask about a line on the board, run an experiment, or explain the idea back. The Windows app starts disconnected. Its interface is in Chinese, with Chinese, bilingual and English lesson options.

[Windows releases](https://github.com/wuxuanren2008-ux/OpenTutor/releases) · [中文](../README.md) · [Build and test](../CONTRIBUTING.md) · [Privacy](../SECURITY.md)

![A lesson showing each swap in a bubble sort](class.png)

## Try it

1. Download `OpenTutor-2.1.0-Windows-x64.zip`, extract it to a writable folder and open `OpenTutor.exe`. Use Edge or Chrome. The portable build includes Python and the web UI.
2. Pick either sample under **示范课堂**. Press Space to play or pause. Open **实验** to change parameters. Playback, the two sample lessons, quizzes and 81 experiments across 13 subjects work without a subscription.
3. For your own lesson, type a topic or choose **添加课件** to attach files. You can mix files and specify ranges like `2-5,8`. Select **逐页讲解** to make one section per selected page, up to eight at once. Choose **全英讲解** for an English lesson.
4. Select **连接 AI**, choose a provider and click **检查本机登录**. If you are signed out, use the sign-in button and complete the official browser flow yourself. Return to the app, select an available model if prompted and click **授权并使用**. Choose **生成课堂** when ready.
5. Use **圈选提问** to ask about a selection or **我来讲** to get feedback. Export Markdown notes or a standalone HTML file with optional embedded narration. Check generated content before sharing.

## Choose your own provider

- **ChatGPT** uses the official [Codex CLI](https://developers.openai.com/codex/cli/) with a ChatGPT login. The CLI handles [authentication](https://developers.openai.com/codex/auth/). Selected page images are optional.
- **Google Antigravity** uses the official [Antigravity CLI](https://antigravity.google/docs/install/). It lists available models and sends selected text. Its [headless interface](https://antigravity.google/docs/cli/headless/) handles lesson generation.
- **Other models** are under **其他模型与离线模式**. Run Ollama locally, select an existing local Magpie gateway, or configure an OpenAI-compatible endpoint. External APIs may charge separately.

If sign-in does not open, run `codex login` or `agy login` in a terminal and check again. The app never asks you to paste subscription passwords, cookies or tokens. The **断开连接** button disconnects OpenTutor while keeping the official CLI signed in.

Subscription requests require network access and may use quota. Selected text, optional pictures, questions and relevant lesson context go to the chosen service. Your CLI or provider may retain session records. No automatic provider fallback is used. Keep `data/` private. Send friends an original release ZIP instead of an installation you have used.

PPTX text and speaker notes work directly. Install [LibreOffice](https://www.libreoffice.org/download/download-libreoffice/) for PPTX previews and legacy PPT or DOC files. OCR and voice support depend on Windows language packs. Review formulas and generated explanations against the source.

MIT licensed. Built with components from [DSH-Grind](https://github.com/SenmuuuuW/dsh-grind). See [notices](../NOTICE.md) for attribution and license details.
