# 網頁版

這個資料夾就是整個網頁版：純靜態檔案，所有計算都在使用者的瀏覽器裡完成，不需要伺服器。

* `index.html`、`css/`、`js/`：畫面與程式（不需要編譯）。
  `js/main.js` 是進入點（狀態、地圖、分頁切換）；`logic.js` 放純計算（和 core/ 的 Python 對照測試）；
  各功能拆在 `search.js`（搜尋與自動補全）、`poi.js`（周邊設施）、`finance.js`（房貸／新青安、交屋現金、租金、租或買）、
  `watch.js`（看屋清單）、`compare.js`（區域比較）、`value.js`（估價）、`report.js`（行情報告）、`view3d.js`（3D 地圖）。
  新增 js 檔時記得加進 `sw.js` 的 SHELL 清單，離線才打得開。
* `data/`、`img/`：由 `python tools/export_web.py` 從桌面版的資料產生，請不要手動改。
* `sw.js`、`js/update.js`、`manifest.webmanifest`：離線開啟、自動更新與加入手機主畫面。

## 門牌定位

全台 22 縣市按鄉鎮市區下載門牌索引，在瀏覽器內比對行政區、街路段、巷弄和完整門牌。點位供地圖參考，可能與實際出入口不同。查無門牌、無法載入或瀏覽器不支援 gzip 解壓時，沿用道路推估並標示概略位置。原有分享連結和最近搜尋仍可能包含地址。

各縣市提供單位、資料期別、原始網址和檔案 SHA-256 記錄於 [sources.json](data/addresses/sources.json)。各地開放程度不同，均未保證收錄所有門牌。

* 臺中市使用[臺中市政府數位發展局 GIS 門牌資料](https://data.gov.tw/dataset/177460)。其他 19 個縣市使用各地方政府開放資料經 [OpenAddresses](https://github.com/openaddresses/openaddresses/tree/master/sources/tw) 整理的版本，依[政府資料開放授權條款第 1 版](https://data.gov.tw/license)及來源標示的 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 使用。
* 宜蘭縣及連江縣僅有部分門牌。兩縣的索引分開存放，資料取自 [Geofabrik 臺灣摘錄](https://download.geofabrik.de/asia/taiwan.html) 的 © OpenStreetMap 貢獻者，衍生資料庫依 [ODbL 1.0](https://www.openstreetmap.org/copyright) 提供。使用門牌節點與標有門牌的封閉建物頂點平均位置。
* 兩縣查無門牌時，才載入獨立的 `lodging.json.gz`，以完整地址比對[交通部觀光署旅館民宿](https://data.gov.tw/dataset/7780)（政府資料開放授權條款第 1 版）。`tools/lodging_points.py` 只保留通過道路或聚落位置檢查的單一地址座標，排除重複及衝突值。網站標示「旅宿參考位置」。每月隨門牌獨立驗證、更新，下載失敗或筆數異常時沿用舊版。
* 宜蘭部分道路有同巷弄、同奇偶的前後兩筆門牌時，最多相差 24 號且相距 150 公尺內才推估。連江支援村名、鄰別、東西莒和常用異體字，村落門牌不依號碼插值。推估結果均標示「概略位置」。
* 本站統一字形、行政區與巷弄格式，將 WGS84 經緯度保留六位小數，排除座標衝突及不明門牌。無地面層資料時，僅使用樓層座標一致的門牌。搜尋時只載入最近查詢的一區，無須外部地址查詢服務。

### 每月自動檢查

[網頁版部署與資料更新](../.github/workflows/pages.yml) 每月 15 日台灣時間 09:17 檢查 22 縣市。初次部署或上次有來源異常時會一併檢查。其他部署沿用已驗證的索引。要提早檢查，可在 GitHub Actions 的「Run workflow」選擇 main 並勾選門牌更新。

* 19 縣市追蹤 OpenAddresses 的版本化 ZIP 連結，來源整理進度可能落後地方政府。臺中市從市府公開目錄找最新年度和月份的門牌檔。宜蘭、連江共用一份 Geofabrik 臺灣摘錄，先比對檔案校驗值。只有上游版本變動時才下載原始資料。
* 臺中市先讀市府開放資料平臺的 data_store.view 預覽 API。依欄名解析，核對清單總筆數及資料期別後取得市府原檔連結。預覽失敗時重查市府 CSV，官方連線失敗再查 OpenAddresses 並標記備援。較舊的版本不會覆蓋現有資料。
* GitHub Actions 會留意 OpenAddresses 的宜蘭、連江目錄有沒有新增全縣索引（regionwide 或 regionwide-zh），發現時在執行紀錄提醒核對授權，不自動匯入。
* 每個縣市獨立重建及比對。缺少行政區、單區筆數減少超過 10%，或超過 20% 舊門牌消失或大幅移位時，保留該縣市上次通過的資料。更新失敗會記錄到 GitHub 自動回報 Issue 和 `logs/ci/latest.md`，其他縣市仍可更新。全部索引測試與網站資料檢查通過後才存回並部署。
* 在「圖層 → 全台門牌更新紀錄」查看每縣市的資料期別和本站更新日。最近檢查日記錄排程實際執行日。若沒有新資料，本站更新日維持原值。宜蘭、連江顯示摘錄月份。

### 本機驗證與重建

安裝 `python -m pip install osmium==4.4.0` 後，於專案根目錄執行 `python -m tools.update_house_numbers --dry-run` 可連線檢查且不修改網站。省略 `--dry-run` 會更新本機索引、來源與狀態檔。執行 `python -m unittest discover -s tests -p "test_house*.py"` 可離線測試。

重建指定歷史版本時，依 `sources.json` 的 `data` 下載原始檔至網站目錄外，存成 `file` 指定的檔名，執行 `python tools/build_house_numbers.py 原始檔目錄` 或指定縣市，例如 `python tools/build_house_numbers.py 原始檔目錄 A B`。原始檔的 SHA-256 必須與該版紀錄一致。

## 查看全站流量

登入 [Cloudflare Web Analytics](https://dash.cloudflare.com/?to=/:account/web-analytics)，選取 `housepricetw.pages.dev`。右上角的「Last 24 hours」可改日期範圍。報表限有權限的帳號查看，網站訪客無法透過公開站點代號讀取報表。

* 「Page views」是頁面瀏覽次數。「Visits」是從外部網站或直接開啟網站的造訪次數，一次造訪可瀏覽多頁，同一個人也可能有多次造訪。
* 「Page views → Paths」可區分地圖首頁 `/` 與近期走勢 `/trend`。切換縣市、查地址和使用「依條件找房」不額外計為瀏覽。若同一主機日後也接入其他專案，請用路徑篩選本站。
* 「Referer」可查看外部來源，「Device type」可查看手機與電腦占比。保留「Exclude Bots」篩選可減少機器人流量。離線、擋廣告工具或隱私設定可能造成少計。啟用前的流量無法補算。

訪客可從地圖右上角「圖層 → 資料」取消「允許 Cloudflare 統計網站流量」，重新載入後對本瀏覽器的地圖及走勢頁生效。開啟 DNT 或 GPC 時也會停用。統計使用官方 JS，不自訂傳送門牌、預算、工作地點或看屋清單。

GitHub Actions 使用兩個公開站點代號。新站使用 `ATLAS_WEB_ANALYTICS_TOKEN`，舊站使用 `CF_WEB_ANALYTICS_TOKEN`，請勿填入 API 金鑰。自動跳轉時只有目的頁計次。原站流量仍可在舊站報表查看，開發預覽及自動測試不會計次。

執行 `python -m unittest discover -s tests -p test_analytics.py` 可測試設定、排除條件、停用開關，以及擋掉外部統計後的地圖與找房功能。

## 部署與預覽

公開網站為 [台灣房價地圖](https://housepricetw.pages.dev/)。連線時，原本的 GitHub Pages 和暫用站 `tw-homeatlas.pages.dev` 會透過 `js/update.js` 自動轉到新站首頁或近期走勢頁，保留查詢參數與網址片段。跳轉使用 `location.replace`，按上一頁可直接回到來訪前的網頁。離線時仍可使用原站已快取的內容。分享、浮水印及報表頁尾均指向新站。

### 移轉舊站看屋清單

清單只存於原裝置的瀏覽器。從舊網址開啟地圖或近期走勢時，若找到尚未移轉的清單，會在跳轉前顯示筆數。按「同意並移轉」後，新分頁會自動合併清單並返回新站。略過時只跳轉，不複製資料。沒有清單或已完成移轉時會直接跳轉。

若已在新站、先前略過或想再次移轉，請用原裝置與瀏覽器開啟[新站的「我的看屋」](https://housepricetw.pages.dev/?backup=1)，展開「從舊站移入看屋清單」，選擇原本使用的站台。這個入口直接開啟獨立移轉頁，即使舊首頁仍使用舊版快取也可以操作。

* 僅複製看屋物件，包含地址、位置、價格、筆記、評分、檢查表與行程。同一物件編號以新站資料為準。舊清單保留，兩站之後各自編輯，不會自動同步。
* 清單透過瀏覽器的 `postMessage` 在兩個分頁之間傳遞，不放入網址或送到伺服器。接收頁核對開啟分頁及來源，確認寫入成功才回覆。預算、上班地點、貸款、建案與區域追蹤設定及附近店家暫存不隨清單移轉。
* 若瀏覽器阻擋新分頁、需要移轉其他設定或換裝置，可到原站備份頁按「匯出備份」，再到新站按「匯入」。備份頁使用 `?backup=1` 暫停跳轉。完整備份可能覆蓋新站的預算等設定，請妥善保存檔案。原瀏覽器已清除的資料需從既有備份還原。

### 發布流程

資料排程和程式更新共用 `pages.yml`。GitHub Pages 發布完成建置的版本，Cloudflare 工作另取相同產物，設定新站代號、PWA 與問題回報轉址，推送到 `cf-site` 分支。Cloudflare Pages 專案 `housepricetw` 透過 Git 整合自動發布該分支的 `site/` 目錄，不執行額外建置。工作流程會比對正式站的 `sw.js`，不需要本機電腦開機或登入 Wrangler。請在 `main` 修改原始碼，避免手動編輯產物分支。

部署時，`tools/ci.sh` 將同一個版本號寫入首頁、近期走勢頁與 `sw.js`。兩個入口在開啟、恢復連線或回到頁面時檢查更新。完整下載且核對頁面版本後，尚未操作的頁面會自動重載一次。已在操作的分頁等下次開啟再套用新版。未經部署的本機預覽沒有版本號，因此不註冊離線快取。

執行 `python -m unittest discover -s tests -p test_web_update.py` 可用 Playwright 模擬連續發布、離線開啟和未儲存的看屋資料。執行 `python -m unittest discover -s tests -p test_site_redirect.py` 可測試舊網址、流量計次與清單備份入口。

在自己電腦上預覽：在專案資料夾執行 `python -m http.server 8000 --directory web`，用瀏覽器開 http://localhost:8000 。
（直接雙擊 index.html 不行，瀏覽器不允許 file:// 讀取資料檔。）
