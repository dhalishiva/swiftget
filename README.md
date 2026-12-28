# SwiftGet 1.3.0

SwiftGet is a Linux desktop download manager for HTTP and HTTPS files. Review each download, sort files into folders automatically, pause transfers and replace expired links without losing verified progress. The desktop app works on its own. Chrome integration and video-page downloads are optional.

[Install on Ubuntu](#install-on-ubuntu) · [Connect Chrome](#enable-chrome-integration) · [Video support](#video-support) · [Troubleshooting](#troubleshooting) · [Tests](#tests)

![SwiftGet desktop showing active, paused and completed downloads](previews/desktop.png)

## Install on Ubuntu

Use a terminal in an Ubuntu **desktop** session. You need administrator access to install packages. Run the build and the app as your regular user. No account, API key or Python virtual environment is required.

### 1. Get the source and build the installer

Start in a writable directory where you want to keep the project. Run these commands in order.

```sh
sudo apt update
sudo apt install git dpkg zip fakeroot
git clone https://github.com/dhalishiva/swiftget.git
cd swiftget
sh ./build.sh
```

If you downloaded the source ZIP, extract it, open a terminal in the folder containing `build.sh` and `README.md`, install the build tools above and run `sh ./build.sh`. Skip the clone and `cd` commands.

The build writes two files **one directory above** the project. Rebuilding there replaces outputs with the same names.

| Output | Purpose |
| --- | --- |
| `../swiftget_1.3.0_all.deb` | Desktop app, menu launcher, Chrome extension and native messaging host |
| `../SwiftGet-Chrome-1.2.0.zip` | Separate copy of the same extension, only needed for a manual install |

The desktop app is **1.3.0** and the bundled extension is **1.2.0**. This pairing is intentional.

### 2. Install and launch

Stay in the folder containing `build.sh`. The `../` in this command points to the installer you just built.

```sh
sudo apt install ../swiftget_1.3.0_all.deb
swiftget
```

If you already have the installer, open a terminal in its folder and use `sudo apt install ./swiftget_1.3.0_all.deb` instead. You can also launch **SwiftGet** from the application menu.

APT installs Python 3, PyGObject, GTK 3, SVG support and CA certificates. The package declares Python 3.5+ and GTK 3.18+ as minimums. Use a supported Ubuntu release for internet access.

### 3. Check your first download

1. In **SwiftGet**, click **Add links** or press **Ctrl+N**.
2. Paste this repository's small icon URL on its own line and click **Review downloads**.

   ```text
   https://raw.githubusercontent.com/dhalishiva/swiftget/main/extension/icon128.png
   ```

3. Check that **File name** is `icon128.png` and **Save to** ends in `SwiftGet/Images` on a fresh install. Click **Start download**.
4. When the row appears under **Finished**, click its folder icon to see the file. You can stop here if you only need the desktop app.

## Enable Chrome integration

1. Install the desktop package on the same computer as Chrome. The package registers a local helper that lets Chrome open SwiftGet.
2. Enter `chrome://extensions` in Chrome's address bar. Turn on **Developer mode**, then click **Load unpacked**.
3. Press **Ctrl+L** in the folder chooser, enter the path below and select the folder containing `manifest.json`.

   ```text
   /usr/share/swiftget/extension
   ```

4. Pin **SwiftGet** from Chrome's extensions menu. Open its popup and look for **Connected**. Click **Open download manager** to verify that the desktop window opens.
5. Refresh any tabs that were open during setup. Right-click a direct file link and choose **Download with SwiftGet**, or paste the test URL above into the popup and click **Review in SwiftGet**.

Use just one copy of the extension. If you prefer the separate ZIP, extract it into a permanent directory and select that directory in step 3. Keep the extracted files in place. The extension uses Manifest V3 and declares Chrome 88 as its minimum version.

[View the extension popup](previews/extension.png) · [View the confirmation window](previews/confirmation.png)

**Use SwiftGet for downloads** is enabled by default. On supported pages the extension handles ordinary clicks on same-origin links with a download attribute before the browser requests the file. For server-directed downloads Chrome can start its own request before identifying a download. The extension cancels that copy at the filename stage. Chrome may show a canceled entry. If the desktop helper cannot open a confirmation, check the extension for an error and retry. You can switch capture off to save in Chrome. Incognito, downloads initiated by other extensions, browser-local blob or data URLs and files Chrome flags during capture stay in Chrome. Use Chrome for sign-in links, single-use tokens and form submissions.

## Confirm downloads and choose a folder

Every new link waits for **Start download**. Edit the download link, file name or **Save to** folder in the confirmation window. Use **Browse** to select a directory or enter its full path. Cancel or close this window to discard the request. Multiple links are presented in order. Unreviewed links are stored separately from active jobs. **Resume all** cannot start them.

SwiftGet creates a folder called **SwiftGet** in your system Downloads folder. The initial destination follows the file extension. Changing the extension updates the suggested folder until you specify your own path. Click **Use suggested folder** to switch back. The new root can be changed in Preferences. Existing downloads and partial files from earlier releases keep their original paths.

| Subfolder | Examples |
| --- | --- |
| Audio | MP3, FLAC, WAV |
| Video | MP4, MKV, WebM, video pages |
| Compressed | ZIP, RAR, 7Z, TAR.GZ, ISO |
| Documents | PDF, DOCX, TXT, CSV |
| Images | JPG, PNG, WebP |
| Programs | DEB, RPM, AppImage, EXE |
| temp | Unknown types and incomplete transfers |

SwiftGet suggests names from Chrome, the link or a video page title without requesting the file. For streamed video it adds the actual media extension once known. For new downloads the partial file or video work directory stays in **SwiftGet/temp** while downloading or paused, even with a custom final destination. On completion the file moves to the confirmed folder. Unknown formats remain in **temp** unless you choose another destination. Do not empty this folder indiscriminately, as it can contain completed files. Existing files are kept and duplicate names are numbered.

**Show video download button** is enabled by default. Click **Download video** near the top right of a visible HTML video player, including YouTube watch pages, Shorts and embeds. If controls are missing, allow the extension on the site and refresh the tab. Try the regular player view outside fullscreen. Both switches are independent. Disable other download managers' Chrome extensions if they compete for downloads.

## Video support

Direct video files use SwiftGet. YouTube links, HLS/DASH manifests and supported video pages backed by browser-local media sources use an installed [yt-dlp](https://github.com/yt-dlp/yt-dlp#installation) with FFmpeg. You can paste a YouTube watch link directly into **Add links**. The helper selects the default best available format for one video. Only download material you have permission to save. DRM, private sessions, live streams and unsupported sites may be unavailable.

For video pages, install the optional helpers if they are available in your Ubuntu repositories.

```sh
sudo apt install yt-dlp ffmpeg
yt-dlp --version
ffmpeg -version
```

For YouTube, use a current [yt-dlp installation](https://github.com/yt-dlp/yt-dlp#installation) with [EJS and a supported JavaScript runtime](https://github.com/yt-dlp/yt-dlp/wiki/EJS). SwiftGet checks for Deno (`deno`), QuickJS (`qjs`) and Node.js (`node`) in that order. If your release provides QuickJS, run `sudo apt install quickjs` and check `command -v qjs`. If the distribution packages are unavailable or outdated, follow the upstream instructions linked above. SwiftGet also looks in `~/.local/bin` and `~/.deno/bin`.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| The build cannot find `build.sh` | Run `ls build.sh README.md` in the extracted project or cloned folder. Both files must be present. |
| APT cannot find the installer | From the source folder, run `ls -l ../swiftget_1.3.0_all.deb`. If missing, rerun `sh ./build.sh` and resolve the first build error. |
| `swiftget` does not launch | Run `dpkg-query -W swiftget` to check installation, then run `/usr/bin/swiftget` from a desktop terminal to see errors. |
| The extension reports **Offline** | Check the helper files below. Reload the extension and confirm its ID is `fnloammhflehhkifehngoifjeekmfngg`. Snap or Flatpak isolation and managed browser policies can block native messaging. |
| Chrome says a download was canceled | Look for a SwiftGet confirmation window. Turn off **Use SwiftGet for downloads** and retry in Chrome if the link needs a browser session. |
| A video page fails | Check the optional tools above. A direct file download does not need them. |

To check the installed helper and both browser registrations, run the following. All three paths should exist and `bridge.py` should be executable.

```sh
ls -l /usr/share/swiftget/app/bridge.py \
      /etc/opt/chrome/native-messaging-hosts/io.swiftget.bridge.json \
      /etc/chromium/native-messaging-hosts/io.swiftget.bridge.json
```

## Pause and resume website files

Click **Pause** and wait for **Paused**. Use the play button on that same row to resume. Adding the URL again starts a separate job.

- When the server supports byte ranges and provides a validator, SwiftGet records the missing ranges. It requests those ranges on resume, including after reopening the app. A changing redirect address is accepted when the server confirms the file identity.
- **Connection held** means SwiftGet has suspended reads on the existing stream. Leave the app open and minimize it if needed. The server can time out or close this connection, especially during a long pause. After disconnecting, continuing from a saved offset depends on server support.
- **Cannot resume** means the server or partial file could not be verified. The play button offers **Retry resume** to keep the partial file or **Restart from zero** to discard it and begin again. Cancel leaves the partial file intact. A partial download from an older version without a matching progress record may require a restart.
- These behaviors apply to regular HTTP(S) file downloads. Video-page downloads use yt-dlp's own resume logic.

### Replace an expired download link

1. Get a fresh direct download link for the same file. If Chrome opens a new SwiftGet confirmation, copy its link and cancel that confirmation.
2. Right-click the original **Paused** or **Failed** download and choose **Properties**. You can also open **Properties** from the **Unable to resume this file** dialog.
3. Paste the new URL into **Download link**. Choose **Save & resume** to continue immediately or **Save** to stay paused.

SwiftGet checks the link before changing the queue. With saved progress, the server must support byte ranges and supply a file version identifier. A different mirror or a changed identifier may require fetching the saved ranges again to compare their contents. The check leaves your partial file in place. If it fails or you cancel, the previous link stays in use. Saving a replacement closes any held connection.

[View the Properties window](previews/properties.png). The original filename and destination stay the same. Active downloads, completed files and video-page downloads have read-only properties.

## Desktop controls

- Click **Add links** (Ctrl+N), paste one URL per line and click **Review downloads**. A URL on the clipboard can prefill the dialog. You can also drop links on the window or use `swiftget 'https://example.org/file.zip'`.
- Use the sliders button for the default folder, simultaneous downloads (1–6, default 3) and connections per file (1–64, default 64). Use Ctrl+F to search by name.
- Pause a transfer before removing it. Removing an unfinished download permanently discards its partial data after confirmation.
- Click **×** on a finished row to choose **Remove from list** (keep the file) or **Move to Trash** (recover it from Files → Trash). **Clear history** always keeps completed files. SwiftGet never falls back to permanent deletion for finished files. If the file has changed since downloading with 1.1, use the file manager instead. For older entries the app checks the current file at the recorded path when you open the dialog. Files with duplicate names are numbered.
- Minimize to keep downloading. Quitting with active jobs asks to pause them. Click **Resume all** after reopening. Interrupted and queued transfers reopen paused. Pending confirmations reopen without starting. A blocked server may delay pause until a read finishes.
- The connection limit applies separately to each download. SwiftGet uses up to 64 simultaneous ranges for files of 64 MiB or larger, with fewer ranges for smaller files. Resume splits only the remaining ranges. Supported DASH and HLS video downloads use the same setting for concurrent fragments. Some servers enforce lower limits or throttle parallel requests. Lower the setting if you see errors or slower downloads.
- Parallel transfers depend on byte ranges and a strong ETag or Last-Modified date. SwiftGet uses up to three retries for temporary errors. The speed units shown use powers of 1024.

## Limits and privacy

SwiftGet fetches direct HTTP(S) GET URLs. It does not import cookies, passwords, request bodies, custom headers, protected streams or DRM content. A sign-in link may return HTML. The extension uses the downloads permission for optional capture, storage for preferences and errors, context menus for explicit sends, and native messaging for local communication. A content script runs on HTTP and HTTPS pages to handle explicit download links and position the video button. It only sends a video request on a user click. For a browser-local stream the app receives the page address so yt-dlp can resolve the video. Files go directly to the chosen directory without Chrome's normal download scanning. Only download files you trust.

Pending links and queue history, including potentially sensitive URL parameters, are stored locally in `~/.local/share/swiftget/` with access restricted to your user. New partial transfers use `swiftget-*.part` files and `swiftget-*.video` directories in the temp folder. No web server, user account or cloud service is required.

## Upgrade

Pause any active transfers and quit SwiftGet. If you cloned the repository, run these commands from its root.

```sh
git pull --ff-only
sh ./build.sh
sudo apt install ../swiftget_1.3.0_all.deb
```

These commands target desktop version 1.3.0. Use the new package filename when building a later version. Your queue and settings stay in your home directory. Upgrading from 1.2.x keeps extension 1.2.0. From 1.0 or 1.1, reload the extension at `chrome://extensions` and refresh open tabs. If you loaded a separate copy, replace its extracted files first. Unpacked extensions do not update from the Chrome Web Store.

## Remove

Remove the extension at `chrome://extensions`, quit SwiftGet and run `sudo apt remove swiftget`. Saved files and local history remain. Remove unfinished rows before uninstalling if you want partial files deleted too.

## Tests

From the project root, run the Python tests and Chrome worker checks. Node.js is only needed here for the JavaScript tests. The transfer tests start a temporary HTTP server on `127.0.0.1` and need permission to open local sockets. They use generated files and require no internet access.

```sh
sudo apt install python3 python3-gi gir1.2-gtk-3.0 librsvg2-common nodejs
/usr/bin/python3 -m unittest discover -s tests -v
node tests/extension.js
```

Run the GTK checks from a graphical test session. Give each test a fresh home under `/tmp` to keep test downloads separate from your real queue.

```sh
HOME="$(mktemp -d /tmp/swiftget-test.XXXXXXXX)" /usr/bin/python3 tests/review_ui.py
HOME="$(mktemp -d /tmp/swiftget-test.XXXXXXXX)" /usr/bin/python3 tests/resume_ui.py
HOME="$(mktemp -d /tmp/swiftget-test.XXXXXXXX)" /usr/bin/python3 tests/link_ui.py
```
