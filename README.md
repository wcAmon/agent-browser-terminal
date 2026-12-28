# agent-browser-terminal

給 Tailscale tailnet 用的網頁終端，加上一個**看得見的 agent 瀏覽器**：在手機或電腦上接回 tmux，讓裡面的 agent 操作瀏覽器，同時在旁邊的頁面看著它做、隨時接手。

- **終端**：接回這台機器上的 tmux session。關掉網頁，工作還在。
- **瀏覽器**：您和 agent 用同一個瀏覽器、看到同樣的分頁。需要登入的網站由您自己登入，agent 不經手密碼。
- **展示**：pi 把圖片、影片、網頁設計和要討論的內容放上一個頁面，在共用瀏覽器裡給您看。
- **送出前先問**：agent 要按「送出、儲存、刪除」之類的按鈕、按 Enter 或上傳檔案前，會先跳出確認。
- **只在 tailnet 內**：安裝程式自動用這台機器的 MagicDNS 名稱設定 HTTPS 網址，不需要另外的網域、憑證或帳密，也不會公開到網際網路。
- **用到才開**：打開瀏覽器頁面或 agent 下第一個指令時才啟動，沒人用 5 分鐘後自動關閉，登入狀態會保留。

## 安裝

需要 Linux（systemd）、Python 3.12 以上、tmux、Docker，以及已登入的 Tailscale。已在 Ubuntu 的 arm64 與 x86_64 實機安裝驗證；瀏覽器改用 Google Chrome 之後只實測過 x86_64。不支援 macOS 與 rootless Docker。

**1. 準備機器**（Ubuntu／Debian）

```sh
sudo apt install tmux python3-venv docker.io
sudo usermod -aG docker $USER      # 重新登入後生效；docker 群組的權限等同 root
curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up
```

**2. 打開 MagicDNS 與 HTTPS**（整個 tailnet 只需做一次）

在 [Tailscale 管理頁的 DNS](https://login.tailscale.com/admin/dns) 啟用 **MagicDNS** 和 **HTTPS Certificates**。機器名稱會出現在公開的憑證透明度紀錄裡，名稱不要含機密。

**3. 安裝**

```sh
git clone https://github.com/wcAmon/agent-browser-terminal.git
cd agent-browser-terminal
python3 install.py install
```

完成後會印出網址，例如 `https://<機器>.<tailnet>.ts.net:9443/`，在同一個 tailnet 的手機或電腦打開即可。

安裝程式會檢查上面每一項，缺什麼就說明怎麼補，不會動到其他 `tailscale serve` 設定；埠已被使用或開了 Funnel 時會拒絕安裝。只有修改 `tailscale serve` 那一步可能要求 sudo（執行過 `sudo tailscale set --operator=$USER` 就不需要）。

**4. 讓 pi 使用瀏覽器**

```sh
python3 install.py pi
```

需要 [pi](https://pi.dev) 1.9 以上，以及 Node.js 24.22.3 以上的 24.x 或 26.13.1 以上。設定目錄不是預設位置時，前面加上 `PI_CODING_AGENT_DIR=…`。重新啟動 pi 後，請它「打開 example.com 並截圖」試試。

### 選項

更新時會沿用上次的選項。可重複的選項一旦給了，就取代整份清單。

| 選項 | 說明 |
|---|---|
| `--https-port 9443` | tailnet 上的 HTTPS 埠 |
| `--allow 帳號` | 允許的 Tailscale 帳號，可重複；預設是這台機器的擁有者。使用 tag 的機器必須指定 |
| `--allow-device 名稱` | 另外允許的裝置（MagicDNS 名稱或 tailnet IP），例如 Linux 筆電，可重複 |
| `--only-device 名稱` | 只准清單上的裝置連線，可重複；帳號下新增的裝置要加進來才能用。預設不限定 |
| `--dir 路徑` | 新 session 可選的起始目錄，可重複 |
| `--start-url 網址` | 瀏覽器第一次啟動時開的網頁，可重複 |
| `--allow-private 主機:埠` | 瀏覽器可以連的內部網址，可重複；預設只能連公開網站 |
| `--lang zh-TW`、`--idle-seconds 300` | 瀏覽器語言、沒人用多久後關閉 |
| `--agent-start-if '指令'` | agent 要啟動瀏覽器前先執行的指令，結束碼是 0 才准啟動，見下方；預設不限制，給空字串可取消 |
| `--pi-confirm off` | pi 在瀏覽器送出、刪除、上傳等動作前不再問您，自己做完，見「安全」；預設 `on`。平常在 pi 裡用 `/browser-confirm` 切換即可 |
| `--show-port 9453` | pi 展示內容的本機埠，見「看 pi 展示的內容」；0 是關閉 |
| `--name 名稱` | 同一台機器安裝第二份時使用 |

```sh
git pull && python3 install.py install       # 更新（用過 pi 擴充的話，再執行一次 install.py pi）
python3 install.py install --rebuild         # 重建容器，取得新版 Chrome；不會自動更新，建議定期執行
python3 install.py status
python3 install.py uninstall                 # 保留登入資料與截圖；加 --purge 一併刪除
```

## 使用

- **登入網站**：在「瀏覽器」頁自己登入，之後 agent 就能操作。密碼與驗證碼不要交給 agent。
- **接手**：直接在頁面上點和打字。下拉選單、對話框、中文輸入法都能用。
- **截圖**：agent 存的截圖和您從終端頁上傳的圖片都在「截圖」頁。
- **自動暫停**：頁面放在背景 1 分鐘或 30 分鐘沒操作會暫停，點一下就恢復。

### 看 pi 展示的內容

跟 pi 說「把這幾張圖放出來給我比較」「做三個首頁設計讓我選」，它會用 `show_page` 工具把內容放上 `http://localhost:9453/`，並在「瀏覽器」頁開一個「pi 展示」分頁。之後有新內容或修改，分頁會自己更新；左側可以回頭看之前的頁面。

- 能放 Markdown、圖片、影片、音訊、PDF 和 HTML 設計（單一檔案會自動帶上它引用的圖和 CSS；也可以給有 `index.html` 的資料夾）。
- 這個頁面跟著 pi 啟動和結束，同時開好幾個 pi 時共用同一份內容。保留最近 50 頁，存在 `~/.local/state/<名稱>/show/`。
- 頁面只能看，要回覆請在終端跟 pi 說。
- 「瀏覽器」頁只傳畫面，**沒有聲音**；要聽的檔案請 pi 放到「截圖」頁讓您下載。

### 預覽這台機器上的網頁

除了上面的展示頁，瀏覽器預設連不到這台機器。網頁需要自己的伺服器才能跑時，可以放行幾個專用的埠：

```sh
python3 install.py install --allow-private localhost:4700 --allow-private localhost:4701
```

pi 會知道有哪些埠可用。伺服器只需要聽 `127.0.0.1`；其他本機服務仍然連不到。請選平常沒有服務在用的埠：放行之後，瀏覽器裡的任何網頁都可能連到它。

### 限制 agent 何時能開瀏覽器

`--agent-start-if` 適合機器有不同用途時段的情況，例如只在推論服務運作時才讓 agent 開瀏覽器：

```sh
python3 install.py install --agent-start-if 'systemctl --user is-active --quiet my-llm.service'
```

指令不成功時，agent 會收到說明（包含指令印出的文字），並請您自己打開「瀏覽器」頁。您打開頁面不受這個條件限制；瀏覽器已經開著時，agent 也可以使用。

## 安全

能打開這個網頁的人，就等於擁有安裝者的 shell。

- **誰能進來**：必須是允許的 Tailscale 帳號，而且來源是該帳號自己、沒有 tag 的 macOS、iOS、Windows 或 Android 裝置。帳號往往也登入在伺服器上，這樣伺服器被入侵時不會變成跳板。作業系統由裝置自行回報，不能取代 [Tailscale ACL](https://tailscale.com/kb/1018/acls)。
- **身分從哪來**：`tailscale serve` 會填入帳號與來源位址，並覆蓋外部送來的同名標頭。服務只聽 unix socket，放在只有安裝者能進入的目錄。另有 Origin 與 CSRF 檢查。
- **瀏覽器的隔離**：容器沒有網路，唯一出口是過濾 proxy，只放行公開 IPv4 位址；除了 pi 的展示頁和 `--allow-private` 放行的位址，這台機器、區網、tailnet 都連不到。容器沒有任何 capability、檔案系統唯讀，並保留 Chrome 自己的 sandbox。
- **展示頁**只聽 `127.0.0.1`、只能讀，並檢查 Host，其他網站讀不到內容，也不能經由它對 pi 下指令。
- **確認機制的限度**：它依元素名稱判斷，用來防失手，**不是安全邊界**。名稱可能誤導，而且 agent 本來就有這台機器的 shell，技術上能繞過。執行 JavaScript、讀取 cookies、連其他瀏覽器等指令一律不開放給 agent 工具。
- **關掉確認**（在 pi 輸入 `/browser-confirm off`，`on` 恢復，不加參數顯示目前設定）：立即對所有開著的 pi 生效，更新後也會保留。關掉後，pi 會用您已登入的帳號直接送出、刪除，做錯了可能無法復原；網頁裡的文字也可能誘導它做您沒要求的事。想看著它做時，請開著「瀏覽器」頁，隨時可以接手。
- **登入資料**在 `~/.local/state/agent-browser-terminal/browser/profile`，等同您的網站帳號，請勿複製或分享。

## 架構

```
手機／電腦 ──HTTPS──▶ tailscale serve :9443 ──unix socket──▶ abt.app ──▶ tmux
                      （帳號、來源位址）                        │
                                                                ▼ DevTools（即時畫面與輸入）
      agent（pi）──▶ pi/ 擴充（確認規則）──▶ bin/agent-browser ──▶ Chrome 容器 ──▶ abt.egress ──▶ 公開網站
```

| 路徑 | 內容 |
|---|---|
| `install.py` | 安裝、狀態、移除（只用標準函式庫） |
| `abt/` | 網頁伺服器：`auth` 權限、`terminal` tmux、`browser` 即時畫面、`egress` 過濾 proxy、`run` 啟動容器；`pages/`、`static/` 是前端，沒有建置步驟 |
| `container/` | 瀏覽器容器：Dockerfile、啟動與閒置關閉、seccomp |
| `pi/` | pi 擴充：`policy.ts` 決定哪些動作直接做、先確認或拒絕；`show.ts` 是展示頁 |

安裝後的程式在 `~/.local/share/<名稱>/`，資料在 `~/.local/state/<名稱>/`，三個 systemd 使用者服務是 `<名稱>`、`<名稱>-browser`、`<名稱>-egress`。記錄：`journalctl --user -u agent-browser-terminal`。

## 測試

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/python -m pytest tests                    # 終端測試使用獨立的 tmux，不碰您的 sessions
npm ci --prefix pi --ignore-scripts --omit=peer --legacy-peer-deps                 # 展示頁的測試需要 marked
node --test tests/*.test.mjs                        # 確認規則與展示頁（Node.js 24 以上）
python3 tests/e2e_browser.py                        # 真的啟動容器，使用假網站與臨時資料；需要時加 DOCKER="sudo -n docker"
```

## 第三方軟體

- [agent-browser](https://github.com/vercel-labs/agent-browser)（Apache-2.0）：瀏覽器操作指令，建容器時下載固定版本並核對 SHA-256。
- [pi-agent-browser-native](https://github.com/fitchmultz/pi-agent-browser-native)（MIT）：pi 的 `agent_browser` 工具，由 npm 安裝固定版本。
- [Google Chrome](https://www.google.com/chrome/)（[Google 服務條款](https://www.google.com/chrome/terms/)，非開放原始碼）：建容器時從 Google 的套件庫安裝。
- [marked](https://github.com/markedjs/marked)（MIT）：展示頁的 Markdown，由 npm 安裝固定版本。
- [xterm.js](https://github.com/xtermjs/xterm.js)（MIT）：放在 `abt/static/vendor/xterm/`，含授權文字。
- `container/seccomp.json` 改自 [Playwright](https://github.com/microsoft/playwright)（Apache-2.0）的 seccomp 設定，增加了 `chroot`；授權文字在 `third_party/playwright/`。

## 授權

Copyright 2026 wcAmon。以 [Apache License 2.0](LICENSE) 授權；上面列出的第三方軟體依各自的授權。
