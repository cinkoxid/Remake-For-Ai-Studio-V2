[tampermonkey-link]: https://www.tampermonkey.net/index.php
[violentmonkey-opera]: https://chrome.google.com/webstore/detail/violent-monkey/jinjaccalgkegednnccohejagnlnfdag
[violentmonkey-link]: https://violentmonkey.github.io
[lemur-browser-link]: https://play.google.com/store/apps/details?id=com.lemurbrowser.exts
[devmode-enable]: https://www.tampermonkey.net/faq.php#Q209
[opera-search-results-access]: https://help.opera.com/en/extensions/content-scripts/
[RFAS-RP-dist]: https://raw.githubusercontent.com/darthalex2014/Remake-For-Ai-Studio/main/Remake_for_AI_Studio_RP_Edition.user.js
[RFAS-dist]: https://raw.githubusercontent.com/darthalex2014/Remake-For-Ai-Studio/main/Remake_for_AI_Studio.user.js

<div align="center">
  <h1>Remake For AI Studio (RP Edition)</h1>
</div>

> All rights to the original software belong to their respective owners. This userscript is not affiliated with or endorsed by Google.

## Highlights

- **1,400+ character cards** with group chat support
- **600+ lorebooks**
- **2,600+ wallpapers** that auto-swap with every reply
- Stack multiple prompts & presets at the same time
- Bring your own API key (**Gemini, ChatGPT, Claude, DeepSeek, OpenRouter**, etc.)
- Tuned for **Desktop & Android**

> [!IMPORTANT]
> - Already using the old **Remake for AI Studio v2.0.0**? You can migrate your chats into **RP Edition**, then **disable the old script** so this new one can run.
> - On first launch, open **📦 Packs & Downloads** to grab the wallpapers, character cards, presets, and lorebooks (**~450 MB** total — download only what you need from `delafil.se` or `workupload.com`), then load them all at once via **Import ZIP / CHARX**.

## Installing the userscript (RP Edition)

### Desktop (Tampermonkey / Violentmonkey)

1. Install a userscript manager: **[Tampermonkey][tampermonkey-link]** (or **[Violentmonkey][violentmonkey-opera]** for Opera).
2. Click -> **[Install Remake for AI Studio (RP Edition)][RFAS-RP-dist]**.

> [!WARNING]
> **Important:**
> In **Chromium**-based browsers (Chrome, Edge, Brave, Vivaldi, etc.) you must:
>
> 1. Open the extensions page (`chrome://extensions`) and enable **"Developer mode"** (details in [Tampermonkey documentation][devmode-enable]).
> 2. If you use **Chromium 138+**, open Tampermonkey extension details and enable **"Allow User Scripts"**.

### Android (Lemur Browser)

1. Install **[Lemur Browser][lemur-browser-link]** from Google Play.
2. Tap the **Extensions icon** (bottom bar) -> **Manage extensions**.
3. Enable **Developer mode** at the bottom, then open **Chrome Web Store** and install **[Tampermonkey][tampermonkey-link]**.
4. Open the **Extensions menu** again and tap **Tampermonkey**.
5. When prompted *"Allow user scripts?"*, tap **Allow**.
6. Download **[Remake_for_AI_Studio_RP_Edition.user.js][RFAS-RP-dist]**.
   - If Tampermonkey opens the install screen automatically, tap **Install**.
   - If Tampermonkey does not open automatically, go to **Tampermonkey Dashboard -> Utilities -> Import from file** and select the downloaded file.
7. Tap **Install**, then verify that **Remake for AI Studio (RP Edition)** is enabled under **Installed Userscripts** and open [Google AI Studio](https://aistudio.google.com/).

**Are there bugs?** 100% yes, there are probably a few minor glitches I missed, so please open an issue if you find any!

---

<details>
<summary><b>Legacy version — Remake For AI Studio v2.0.0 (click to expand)</b></summary>

### Desktop (Tampermonkey / Violentmonkey)

1. Install a userscript manager: **[Tampermonkey][tampermonkey-link]** (or **[Violentmonkey][violentmonkey-opera]** for Opera).
2. Click -> **[Install the legacy v2.0.0 script][RFAS-dist]**.

### Android (Lemur Browser)

1. Download **[Remake_for_AI_Studio.user.js][RFAS-dist]**.
2. Install via **Tampermonkey** (or **Dashboard -> Utilities -> Import from file**).
3. Verify it is enabled under **Installed Userscripts** and open [Google AI Studio](https://aistudio.google.com/).

</details>
