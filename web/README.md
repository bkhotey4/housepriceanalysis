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
* 本站統一字形、行政區與巷弄格式，將 WGS84 經緯度保留六位小數，排除座標衝突及不明門牌。無地面層資料時，僅使用樓層座標一致的門牌。搜尋時只載入最近查詢的一區，無須外部地址查詢服務。

更新資料時，依 `sources.json` 的 `data` 下載對應的原檔至網站目錄外，存成 `file` 指定的檔名。若更新期別，請核對來源、同步更新月份與 SHA-256。重建宜蘭和連江須安裝 Python 套件 `osmium`。於專案根目錄執行 `python tools/build_house_numbers.py 原始檔目錄` 或指定縣市，例如 `python tools/build_house_numbers.py 原始檔目錄 A B`。確認測試通過再提交 `web/data/addresses/`。實價登錄排程不重建門牌索引。

## 部署與預覽

部署時，`tools/ci.sh` 將同一個版本號寫入首頁、近期走勢頁與 `sw.js`。兩個入口在開啟、恢復連線或回到頁面時檢查更新。完整下載且核對頁面版本後，尚未操作的頁面會自動重載一次。已在操作的分頁等下次開啟再套用新版。未經部署的本機預覽沒有版本號，因此不註冊離線快取。

執行 `python -m unittest discover -s tests -p test_web_update.py` 可用 Playwright 模擬連續發布、離線開啟和未儲存的看屋資料。

在自己電腦上預覽：在專案資料夾執行 `python -m http.server 8000 --directory web`，用瀏覽器開 http://localhost:8000 。
（直接雙擊 index.html 不行，瀏覽器不允許 file:// 讀取資料檔。）
