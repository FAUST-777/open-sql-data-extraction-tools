/**
 * 本體 Sheet → 公司 Sheet「付款成功list」銜接同步（第二段）
 * ----------------------------------------------------------------
 * 貼上位置：用「公司帳號」開啟公司 Sheet →「擴充功能」→「Apps Script」→ 貼上本檔
 *
 * 前置條件：本體 Sheet 已分享給公司帳號（檢視者即可）
 *
 * 流程：
 *   1. 讀本體 Sheet「工作表1」：取出「A欄是日期＋B欄是真交易序號」的資料列
 *      （自動略過分隔線文字列、「<-舊的資料->」標記列、空列）
 *   2. 讀公司 Sheet「付款成功list」既有的交易序號 → 去重，只留新資料
 *   3. 新資料依付款時間排序後，「插入在公司 Sheet 最新一筆的正下方」
 *      （不用 appendRow 加表尾：若表下方有手動保留區塊會接錯位置）
 *   4. 失敗時寄 email 通知
 *
 * 使用步驟：
 *   ① 執行 authorizeAndTest（第一次會跳授權，全部允許）→ 看「執行紀錄」確認結果
 *   ② 執行 createScheduledTrigger 建立自動觸發
 *      （週日/一/二 × 凌晨 01:00＋中午 12:00，共 6 個觸發器）
 *   ③ 「檔案 → 專案設定 → 時區」確認是 Asia/Taipei
 *   ④ 之後想確認排程還在不在：執行 listTriggers 看「執行紀錄」
 */

var CONFIG = {
  /** 本體 Sheet（中繼站）ID 與分頁名 */
  SOURCE_SPREADSHEET_ID: 'YOUR_GOOGLE_ID',
  SOURCE_SHEET_NAME: '工作表1',

  /** 公司 Sheet 分頁名（本腳本綁在公司 Sheet 上，不需填 ID） */
  TARGET_SHEET_NAME: '付款成功list',

  /** 只寫前 9 欄（A~I）：付款時間、交易序號、訂單編號、KOL、Billing×2、金額、供應商、
   *  當月匯率（Python 端自動填）。J 之後（cancele price…）是手填欄，永遠不碰。 */
  DATA_COLUMNS: 9,

  /** 失敗通知信箱；留空 '' 則寄給執行本腳本的帳號自己 */
  NOTIFY_EMAIL: '',

  /** 自動觸發：週日/一/二 × 凌晨 01:00＋中午 12:00，共 6 個時段（2026-07-28 用戶定案）。
   *
   *  與 Python 端的交棒（Python 排程 2026-09-08 已改成上班時段，因為它要連 VPN）：
   *    Python 週一 10:00 ──→ 週一 12:00 這班接手
   *    Python 週一 12:00 ──→ 與中午場同窗，可能錯過 → 週二 01:00 接手
   *    Python 週二 10:00 / 11:00 ──→ 週二 12:00 接手（趕上同事 14:00 看資料）
   *    Python 週二 12:00 ──→ 與中午場同窗，可能錯過 → 下週日 01:00 接手
   *  所以 6 個時段沒有一個是多餘的，週日 01:00 的作用就是撿週二 12:00 的漏網資料。
   *  註：atHour(h) 是「該小時內隨機一分鐘」而非準點，這就是「同窗可能錯過」的原因。
   *
   *  重複跑安全：有交易序號去重，沒新資料就什麼都不做。
   *  註：本腳本只讀本體 Sheet、寫公司 Sheet，不碰 DB（連 DB 的是 Python 端）。 */
  SCHEDULE_WEEKDAYS: [ScriptApp.WeekDay.SUNDAY, ScriptApp.WeekDay.MONDAY, ScriptApp.WeekDay.TUESDAY],
  SCHEDULE_HOURS: [1, 12],

  /** 失敗通知冷卻（小時）：同一天凌晨＋中午兩場若持續故障，
   *  冷卻期內只寄第一封，不重複轟炸。 */
  NOTIFY_COOLDOWN_HOURS: 6,
};

/** 手動測試一次（第一次執行會跳授權） */
function authorizeAndTest() {
  syncPrivateToCompany();
}

/** 建立／重建排程：SCHEDULE_WEEKDAYS × SCHEDULE_HOURS 跑 syncPrivateToCompany
 *（會先清掉本函式的舊觸發器再重建；同專案其他人的觸發器不受影響） */
function createScheduledTrigger() {
  var handler = 'syncPrivateToCompany';
  var triggers = ScriptApp.getProjectTriggers();
  for (var i = 0; i < triggers.length; i++) {
    if (triggers[i].getHandlerFunction() === handler) {
      ScriptApp.deleteTrigger(triggers[i]);
    }
  }
  var days = CONFIG.SCHEDULE_WEEKDAYS;
  var hours = CONFIG.SCHEDULE_HOURS;
  var count = 0;
  for (var j = 0; j < days.length; j++) {
    for (var k = 0; k < hours.length; k++) {
      ScriptApp.newTrigger(handler)
        .timeBased()
        .everyWeeks(1)
        .onWeekDay(days[j])
        .atHour(hours[k])
        .create();
      count++;
    }
  }
  Logger.log('已建立 ' + count + ' 個每週觸發器（週日/一/二 × ' + hours.join(':00、') + ':00）');
}

/** 檢查排程實際狀態：貼上程式碼 ≠ 觸發器已建立，只有跑過 createScheduledTrigger 才算數。
 *  執行本函式看「執行紀錄」，可確認目前到底有幾個觸發器。
 *  註：atHour(h) 是「該小時內隨機一分鐘」，不是準點，例如 atHour(12) 落在 12:00~13:00。 */
function listTriggers() {
  var ts = ScriptApp.getProjectTriggers();
  Logger.log('本專案共 ' + ts.length + ' 個觸發器');
  for (var i = 0; i < ts.length; i++) {
    Logger.log('  ' + ts[i].getHandlerFunction() + ' | ' + ts[i].getEventType());
  }
  var mine = ts.filter(function (t) { return t.getHandlerFunction() === 'syncPrivateToCompany'; });
  var expected = CONFIG.SCHEDULE_WEEKDAYS.length * CONFIG.SCHEDULE_HOURS.length;
  Logger.log(mine.length === expected
    ? '✅ syncPrivateToCompany 有 ' + mine.length + ' 個觸發器，符合設定'
    : '⚠️ syncPrivateToCompany 只有 ' + mine.length + ' 個，設定應為 ' + expected +
      ' 個 → 請執行 createScheduledTrigger');
}

/** 主流程 */
function syncPrivateToCompany() {
  try {
    syncPrivateToCompany_();
  } catch (e) {
    notifyFailure_(e);
    throw e; // 讓觸發器紀錄也看得到失敗
  }
}

function syncPrivateToCompany_() {
  // 1) 讀本體 Sheet，取出乾淨的資料列
  var src = SpreadsheetApp.openById(CONFIG.SOURCE_SPREADSHEET_ID)
    .getSheetByName(CONFIG.SOURCE_SHEET_NAME);
  if (!src) throw new Error('本體 Sheet 找不到分頁：' + CONFIG.SOURCE_SHEET_NAME);

  var srcValues = src.getDataRange().getValues();
  var sourceRows = [];
  for (var r = 1; r < srcValues.length; r++) {
    var row = srcValues[r];
    var dt = parseDateValue_(row[0]);
    var txn = String(row[1] || '').trim();
    // 真交易序號 = 純英數且夠長；分隔線、「<-舊的資料->」等標記列在此被略過
    if (!dt || !/^[A-Za-z0-9]{15,}$/.test(txn)) continue;
    sourceRows.push({ dt: dt, txn: txn, values: row.slice(0, CONFIG.DATA_COLUMNS) });
  }
  if (sourceRows.length === 0) {
    Logger.log('本體 Sheet 沒有可同步的資料列');
    return;
  }

  // 2) 讀公司 Sheet：驗證表頭、收集既有交易序號、找最新一筆所在列
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var dst = ss.getSheetByName(CONFIG.TARGET_SHEET_NAME);
  if (!dst) throw new Error('公司 Sheet 找不到分頁：' + CONFIG.TARGET_SHEET_NAME);

  var dstValues = dst.getDataRange().getValues();
  if (dstValues.length === 0) throw new Error('公司 Sheet「' + CONFIG.TARGET_SHEET_NAME + '」是空的（連表頭都沒有），請先確認分頁');
  assertHeadersLookRight_(dstValues[0]);

  var existing = {};
  var anchorRow = 1; // 最新一筆所在列（1-based）；全空表則插在表頭後
  var anchorDt = null;
  for (var d = 1; d < dstValues.length; d++) {
    var dTxn = String(dstValues[d][1] || '').trim();
    if (dTxn) existing[dTxn] = true;
    var dDt = parseDateValue_(dstValues[d][0]);
    if (dDt && (anchorDt === null || dDt.getTime() >= anchorDt.getTime())) {
      anchorDt = dDt;
      anchorRow = d + 1;
    }
  }

  // 3) 去重（含同批重複：本體 Sheet 的「舊的資料」保留區有刻意重複的列）
  var fresh = [];
  var seen = {};
  for (var i = 0; i < sourceRows.length; i++) {
    var s = sourceRows[i];
    if (existing[s.txn] || seen[s.txn]) continue;
    seen[s.txn] = true;
    fresh.push(s);
  }
  if (fresh.length === 0) {
    Logger.log('沒有新資料：公司 Sheet 已是最新（來源 ' + sourceRows.length + ' 筆皆已存在）');
    return;
  }

  // 4) 依付款時間排序（舊→新），插入在最新一筆正下方
  fresh.sort(function (a, b) { return a.dt.getTime() - b.dt.getTime(); });
  var out = fresh.map(function (s) { return s.values; });

  dst.insertRowsAfter(anchorRow, out.length);
  dst.getRange(anchorRow + 1, 1, out.length, CONFIG.DATA_COLUMNS).setValues(out);
  Logger.log('已插入 ' + out.length + ' 筆到「' + CONFIG.TARGET_SHEET_NAME + '」第 ' +
    (anchorRow + 1) + '~' + (anchorRow + out.length) + ' 列（' +
    formatDt_(fresh[0].dt) + ' ~ ' + formatDt_(fresh[fresh.length - 1].dt) + '）');
}

/** 表頭防呆：B 欄應該是交易序號類欄位，避免貼錯分頁或欄位被搬動時寫壞資料 */
function assertHeadersLookRight_(headers) {
  var b = String(headers[1] || '');
  if (!/訂單編號|transaction|交易/i.test(b)) {
    throw new Error('公司 Sheet 第 2 欄表頭是「' + b + '」，不像交易序號欄位。' +
      '欄位順序可能跟本體 Sheet 不一致，已中止以免寫壞資料。');
  }
}

function parseDateValue_(v) {
  if (v === null || v === undefined || v === '') return null;
  if (Object.prototype.toString.call(v) === '[object Date]') {
    return isNaN(v.getTime()) ? null : v;
  }
  var s = String(v).trim();
  var m = s.match(/^(\d{4})[\/\-](\d{1,2})[\/\-](\d{1,2})(?:[ T_](\d{1,2}):(\d{2})(?::(\d{2}))?)?$/);
  if (m) return new Date(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0), +(m[6] || 0));
  return null;
}

function formatDt_(d) {
  return Utilities.formatDate(d, Session.getScriptTimeZone(), 'yyyy-MM-dd HH:mm:ss');
}

function notifyFailure_(e) {
  try {
    // 冷卻：持續故障時，冷卻期內只寄第一封
    var props = PropertiesService.getScriptProperties();
    var last = Number(props.getProperty('lastFailureNotifyAt') || 0);
    var now = new Date().getTime();
    if (now - last < CONFIG.NOTIFY_COOLDOWN_HOURS * 3600 * 1000) return;
    props.setProperty('lastFailureNotifyAt', String(now));

    var to = CONFIG.NOTIFY_EMAIL || Session.getEffectiveUser().getEmail();
    MailApp.sendEmail(to,
      '[MS同步失敗] 本體Sheet → 公司Sheet',
      '同步公司 Sheet 時發生錯誤：\n\n' + (e && e.message ? e.message : e) +
      '\n\n請到 Apps Script「執行項目」查看詳細紀錄。');
  } catch (ignored) {
    // 寄信失敗就算了，主錯誤照樣往外丟
  }
}
