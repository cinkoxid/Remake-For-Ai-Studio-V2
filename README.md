[tampermonkey-link]: https://www.tampermonkey.net/index.php
[violentmonkey-opera]: https://chrome.google.com/webstore/detail/violent-monkey/jinjaccalgkegednnccohejagnlnfdag
[violentmonkey-link]: https://violentmonkey.github.io
[lemur-browser-link]: https://play.google.com/store/apps/details?id=com.lemurbrowser.exts
[devmode-enable]: https://www.tampermonkey.net/faq.php#Q209
[opera-search-results-access]: https://help.opera.com/en/extensions/content-scripts/
[RFAS-dist]: https://raw.githubusercontent.com/darthalex2014/Remake-For-Ai-Studio/main/Remake_for_AI_Studio.user.js

<div align="center">
  <h1>Remake For AI Studio</h1>
</div>

> All rights to the original software belong to their respective owners. This userscript is not affiliated with or endorsed by Google.

## Installing the userscript

### Desktop (Tampermonkey / Violentmonkey)

1. Install a userscript manager: **[Tampermonkey][tampermonkey-link]** (or **[Violentmonkey][violentmonkey-opera]** for Opera).
2. Click -> **[Install the script][RFAS-dist]**.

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
6. Download **[Remake_for_AI_Studio.user.js][RFAS-dist]**.
   - If Tampermonkey opens the install screen automatically, tap **Install**.
   - If Tampermonkey does not open automatically, go to **Tampermonkey Dashboard -> Utilities -> Import from file** and select the downloaded file.
7. Tap **Install**, then verify that **Remake for AI Studio** is enabled under **Installed Userscripts** and open [Google AI Studio](https://aistudio.google.com/).

**Are there bugs?** 100% yes, there are probably a few minor visual glitches I missed, but compared to the native AI Studio bugs they're nothing.
