/* 校园快递驿站包裹管理系统 — 原生 SPA（ADR-0010：单一 Web 形态，移动端/PC 响应式）。 */
const API = "/api/v1";
let token = localStorage.getItem("cpsms_token") || "";
let me = null;

const $ = (id) => document.getElementById(id);

/* 统一 HTML 转义（防存储型 XSS：所有服务端数据进入 innerHTML 前必须转义） */
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function api(method, path, body, headers = {}, signal) {
  const res = await fetch(API + path, {
    method, signal,
    headers: { "Content-Type": "application/json", Authorization: token ? "Bearer " + token : "", ...headers },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({ success: false, message: "响应解析失败" }));
  if (!data.success) throw new Error(data.message || data.code || "请求失败");
  return data;
}

function toast(msg) {
  const t = $("toast");
  t.textContent = msg; t.classList.remove("hidden");
  setTimeout(() => t.classList.add("hidden"), 2600);
}

const STATUS_CN = { IN_TRANSIT: "在途", ARRIVED: "到件·待上架", SHELVED: "已上架", PICKED_UP: "已取件", OVERDUE: "滞留", RETURNED: "已退回" };
const BADGE = { SHELVED: "green", ARRIVED: "orange", OVERDUE: "orange", PICKED_UP: "gray", RETURNED: "red", IN_TRANSIT: "" };
const EX_TYPE_CN = { WRONG_PICKUP: "错取", MISSED_SCAN: "漏扫", DAMAGED: "破损", LOST: "丢失" };

function parcelCard(p, withCode) {
  const code = withCode && p.pickupCode ? `<p>取件码：<span class="code">${esc(p.pickupCode)}</span></p>` : "";
  const loc = p.locationHint ? `<p class="pickup-location"><strong>当前库位</strong> ${esc(p.locationHint)}</p>` : "";
  return `<div class="list-item">
    <span class="badge ${BADGE[p.status] || ""}">${esc(STATUS_CN[p.status] || p.status)}</span>
    <h4>${esc(p.waybillNo)}（${p.sizeType === "LARGE" ? "大件" : "小件"}）</h4>
    ${code}${loc}
    <p class="muted small">入库 ${esc((p.inboundAt || "").replace("T", " ").slice(0, 16))}</p>
  </div>`;
}

/* ---------------- 幂等键（NFR-AVL-03：同一次提交重试复用同一键） ---------------- */
let pendingCheckout = null;
function checkoutKeyFor(sig) {
  if (pendingCheckout && pendingCheckout.sig === sig) return pendingCheckout.key;
  pendingCheckout = { sig, key: crypto.randomUUID() };
  return pendingCheckout.key;
}

/* ---------------- 登录 ---------------- */
async function doLogin() {
  try {
    const r = await api("POST", "/auth/login", { account: $("loginAccount").value.trim(), password: $("loginPassword").value });
    token = r.data.token; me = r.data.user;
    localStorage.setItem("cpsms_token", token);
    enterApp();
  } catch (e) { $("loginMsg").textContent = e.message; }
}

function enterApp() {
  $("view-login").classList.add("hidden");
  $("topbar").classList.remove("hidden");
  $("who").textContent = `${me.displayName}（${me.roles.join("/")}）`;
  const isStaff = me.roles.includes("staff") || me.roles.includes("manager");
  const isProxy = me.roles.includes("proxy");
  $("view-student").classList.toggle("hidden", isStaff || isProxy);
  $("view-staff").classList.toggle("hidden", !isStaff);
  $("view-proxy").classList.toggle("hidden", !isProxy);
  if (me.roles.includes("manager")) $("managerTabBtn").classList.remove("hidden");
  if (isStaff) refreshStaffTabs() + showStaffTab("intake");
  else if (isProxy) refreshProxyTab();
  else refreshStudentTabs() + showStudentTab("myParcels");
}

$("logoutBtn").onclick = async () => {
  try { await api("POST", "/auth/logout"); } catch (e) { /* 令牌已失效也继续清理本地 */ }
  localStorage.removeItem("cpsms_token"); location.reload();
};

function bindTabs(navId, showFn) {
  $(navId).querySelectorAll("button").forEach((b) => (b.onclick = () => showFn(b.dataset.tab)));
}

/* ---------------- 学生端 ---------------- */
function showStudentTab(name) {
  $("studentTabs").querySelectorAll("button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  ["myParcels", "notifications", "checkout", "authorize", "studentProxy", "appeals", "lookup"].forEach((t) => $("tab-" + t).classList.toggle("hidden", t !== name));
  clearPickupInfo();
  if (name === "studentProxy") refreshProxyTab("tab-studentProxy");
  syncStationLoad();
}

// 取件相关页面共用一个提示区，独立刷新，避免重置正在输入的取件码。
let loadPoll, loadExpiry, loadRequest;

function renderStationLoad(data, fallback = "暂无有效数据") {
  clearTimeout(loadExpiry);
  const sampledAt = Date.parse(data?.snapshotAt);
  const age = Date.now() - sampledAt;
  const valid = age >= 0 && age < 60000 && Number.isInteger(data.queueEstimate) &&
    data.queueEstimate >= 0 && ["空闲", "一般", "繁忙"].includes(data.level);
  if (valid) {
    $("stationLoad").dataset.level = data.level;
    $("loadLevel").textContent = data.level;
    $("loadCount").textContent = `约 ${data.queueEstimate} 人`;
    $("loadHint").textContent = data.level === "繁忙" ? data.hint || "" : "";
    const source = data.source === "manual" ? "现场登记" : "人流采样";
    const time = new Date(sampledAt).toLocaleTimeString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false });
    $("loadTime").textContent = `${source} · ${time}`;
    loadExpiry = setTimeout(() => renderStationLoad(null), 60000 - age);
  } else {
    delete $("stationLoad").dataset.level;
    $("loadLevel").textContent = fallback;
    $("loadCount").textContent = $("loadHint").textContent = $("loadTime").textContent = "";
  }
}

async function syncStationLoad() {
  clearTimeout(loadPoll);
  loadRequest?.abort();
  const visible = !document.hidden && !$("view-student").classList.contains("hidden") &&
    ["myParcels", "checkout", "lookup"].some(name => !$("tab-" + name).classList.contains("hidden"));
  $("stationLoad").classList.toggle("hidden", !visible);
  if (!visible) {
    loadRequest = null;
    renderStationLoad(null, "正在查询…");
    return;
  }
  const request = new AbortController();
  loadRequest = request;
  $("loadRefresh").disabled = true;
  const timeout = setTimeout(() => request.abort(), 8000);
  try {
    const { data } = await api("GET", "/station/load", null, {}, request.signal);
    if (loadRequest === request) renderStationLoad(data);
  } catch {
    if (loadRequest === request) renderStationLoad(null, "暂时无法获取排队情况");
  } finally {
    clearTimeout(timeout);
    if (loadRequest === request) {
      loadRequest = null;
      $("loadRefresh").disabled = false;
      loadPoll = setTimeout(syncStationLoad, 10000);
    }
  }
}

$("loadRefresh").onclick = syncStationLoad;
document.addEventListener("visibilitychange", syncStationLoad);

async function refreshStudentTabs() {
  const r = await api("GET", "/my/parcels");
  $("tab-myParcels").innerHTML = r.data.items.length
    ? r.data.items.map((p) => parcelCard(p, true)).join("") + `<p class="muted small">共 ${r.data.total} 件</p>`
    : `<p class="muted">暂无包裹</p>`;
  const n = await api("GET", "/notifications");
  $("tab-notifications").innerHTML = n.data.items.length
    ? n.data.items.map((x) => `<div class="list-item"><span class="badge ${x.status === "DELIVERED" ? "green" : x.status === "UNDELIVERED" ? "red" : "orange"}">${esc(x.status)}</span><h4>${esc(x.templateTitle || x.templateCode)}</h4>${x.content && x.content !== x.templateCode ? `<p>${esc(x.content)}</p>` : ""}<p class="muted small">${esc((x.deliveredAt || x.sendAt || "").replace("T", " ").slice(0, 16))}</p></div>`).join("")
    : `<p class="muted">暂无通知</p>`;
  const ap = await api("GET", "/appeals");
  $("tab-appeals").innerHTML = ap.data.items.length
    ? ap.data.items.map((t) => `<div class="list-item"><span class="badge orange">${esc(t.status)}</span><h4>${esc(t.ticketNo)}</h4><p>${esc(t.description)}</p>${t.conclusion ? `<p>结论：${esc(t.conclusion)}</p>` : ""}</div>`).join("")
    : `<p class="muted">暂无申诉</p>`;
  const m = await api("GET", "/my/parcels?size=100");
  const stock = m.data.items.filter((p) => ["SHELVED", "OVERDUE"].includes(p.status));
  const opts = stock.map((p) => `<option value="${p.parcelId}">${esc(p.waybillNo)}（${p.status === "SHELVED" ? "已上架" : "滞留"}）</option>`).join("");
  /* 自助核销（迭代计划 M2：学生凭取件码自助核销） */
  $("tab-checkout").innerHTML = stock.length ? `
    <label>选择包裹<select id="ckParcelSel">${opts}</select></label>
    <label>取件码<input id="ckCode" placeholder="通知中的取件码，如 A-03-2-4821"></label>
    <div class="btn-row"><button class="btn primary" onclick="doSelfCheckout()">自助核销</button></div>
    <div id="selfCkResult"></div>` : `<p class="muted">暂无待取包裹</p>`;
  $("tab-authorize").innerHTML = `
    <label>选择包裹<select id="authParcel">${opts}</select></label>
    <label>代取人账号（学号/手机号）<input id="authProxy" placeholder="如 stu20260002"></label>
    <label>有效期（小时）<input id="authHours" type="number" value="24" min="1" max="168"></label>
    <div class="btn-row"><button class="btn primary" onclick="doAuthorize()">生成动态码</button></div>
    <div id="authResult" class="list-item hidden"></div>`;
  $("tab-lookup").innerHTML = `
    <label>运单号或快递公司码<input id="lookupNo" placeholder="如 SF20261225001 或顺丰四位码 4821"></label>
    <div class="btn-row"><button class="btn primary" onclick="doLookup()">换查</button></div>
    <div id="lookupResult"></div>`;
}

async function doSelfCheckout() {
  try {
    const parcelId = $("ckParcelSel").value, credential = $("ckCode").value.trim();
    const sig = `${parcelId}|PERSONAL|${credential}`;
    const r = await api("POST", "/outbound/checkout",
      { parcelId, credentialType: "PERSONAL", credential },
      { "Idempotency-Key": checkoutKeyFor(sig) });
    pendingCheckout = null;
    $("selfCkResult").innerHTML = `<div class="list-item"><span class="badge green">出库成功</span><h4>${esc(r.data.message)}</h4></div>`;
    toast(r.data.message);
    setTimeout(refreshStudentTabs, 800);
  } catch (e) { $("selfCkResult").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

async function doAuthorize() {
  try {
    const proxy = $("authProxy").value.trim();
    const r = await api("POST", `/parcels/${$("authParcel").value}/authorizations`,
      { proxyId: proxy || null, validHours: parseInt($("authHours").value) || 24 });
    const box = $("authResult");
    box.classList.remove("hidden");
    box.innerHTML = `<h4>动态码（仅展示一次）</h4><p class="code" style="font-size:26px">${esc(r.data.code)}</p>
      <p class="muted small">授权单号：<code>${esc(r.data.authorizationId)}</code>（转发给代取人）</p>
      <p class="muted small">有效期至 ${esc(new Date(r.data.validTo).toLocaleString("zh-CN"))}</p>`;
  } catch (e) { toast(e.message); }
}

/* ---------------- 代取人视图 ---------------- */
function refreshProxyTab(container = "tab-pickupInfo") {
  $(container).innerHTML = `
    <label>授权单号<input id="pickupAuthId" autocomplete="off" placeholder="收件人转发的授权单号"></label>
    <div class="btn-row"><button class="btn primary" onclick="doPickupInfo()">查看取件信息</button></div>
    <div id="pickupInfoResult" aria-live="polite"></div>`;
  $("pickupAuthId").oninput = () => clearPickupInfo();
}

// 每次查询独立持有计时器，旧响应不能覆盖新授权或已清空的页面。
let pickupView = null;
function clearPickupInfo(message = "") {
  if (pickupView) {
    clearTimeout(pickupView.expiry);
    clearTimeout(pickupView.recheck);
    pickupView = null;
    pendingCheckout = null;
  }
  if ($("pickupInfoResult")) $("pickupInfoResult").textContent = message;
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden && pickupView) clearPickupInfo("请重新查看取件信息");
});
window.addEventListener("pagehide", () => clearPickupInfo());

async function doPickupInfo() {
  clearPickupInfo();
  const id = $("pickupAuthId").value.trim();
  if (!id) return clearPickupInfo("请输入授权单号");
  const view = { id };
  pickupView = view;
  await verifyPickupView(view);
}

async function verifyPickupView(view) {
  try {
    const { data } = await api("GET", `/authorizations/${encodeURIComponent(view.id)}/pickup-info`);
    if (pickupView !== view || view.checkingOut) return;
    const expiry = Date.parse(data.validTo);
    if (data.status !== "VALID" || !(expiry > Date.now())) return clearPickupInfo("授权已失效");
    if (!view.parcelId) {
      view.parcelId = data.parcelId;
      $("pickupInfoResult").innerHTML = `<div class="list-item">
        <h4>包裹编号 · ${esc(data.parcelNo)}</h4>
        <p class="pickup-location" id="proxyLocation"></p>
        <p>核验码：<span class="code">${esc(data.verifyCode)}</span></p>
        <p>有效期至 ${esc(new Date(expiry).toLocaleString("zh-CN"))}</p>
        <label>授权动态码<input id="proxyAuthCode" type="password" inputmode="numeric" maxlength="6" autocomplete="off" placeholder="收件人转发的 6 位动态码"></label>
        <div class="btn-row"><button class="btn primary" onclick="doProxyCheckout()">确认代取核销</button></div>
      </div>`;
    }
    $("proxyLocation").textContent = data.locationHint || data.locationCode || "请联系驿站核实库位";
    clearTimeout(view.expiry);
    view.expiry = setTimeout(() => clearPickupInfo("授权已失效"), expiry - Date.now());
    view.recheck = setTimeout(() => verifyPickupView(view), 5000);
  } catch (e) {
    if (pickupView === view && !view.checkingOut) clearPickupInfo(e.message);
  }
}

async function doProxyCheckout() {
  const view = pickupView;
  if (!view?.parcelId || view.checkingOut) return;
  const credential = $("proxyAuthCode").value.trim();
  if (!/^[0-9]{6}$/.test(credential)) return toast("请输入 6 位授权动态码");
  view.checkingOut = true;
  clearTimeout(view.recheck);
  try {
    const { data } = await api("POST", "/outbound/checkout",
      { parcelId: view.parcelId, credentialType: "AUTHORIZATION", credential },
      { "Idempotency-Key": checkoutKeyFor(`${view.parcelId}|AUTHORIZATION|${credential}`) });
    if (pickupView === view) clearPickupInfo(data.message);
  } catch (e) {
    if (pickupView === view) clearPickupInfo(e.message);
  }
}

async function doLookup() {
  try {
    const r = await api("GET", `/parcels/lookup?query=${encodeURIComponent($("lookupNo").value.trim())}`);
    $("lookupResult").innerHTML = parcelCard(r.data, true) + (r.data.hint ? `<p class="err">${esc(r.data.hint)}</p>` : "");
  } catch (e) { $("lookupResult").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

/* ---------------- 员工/站长端 ---------------- */
function showStaffTab(name) {
  $("staffTabs").querySelectorAll("button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  ["intake", "parcels", "staffCheckout", "overdue", "appealManage", "exceptionLedger", "managerOnly"].forEach((t) => $("tab-" + t).classList.toggle("hidden", t !== name));
  syncDashboard();
}

async function refreshStaffTabs() {
  /* 入库上架 */
  $("tab-intake").innerHTML = `
    <label>运单号<input id="inWaybill" placeholder="扫码或输入运单号" autocomplete="off"></label>
    <label>快递公司<input id="inCompany" placeholder="如 顺丰"></label>
    <label>收件人手机号<input id="inPhone" type="tel" maxlength="11" autocomplete="off" placeholder="请输入 11 位手机号"></label>
    <label>包裹类型<select id="inSize"><option value="SMALL">小件</option><option value="LARGE">大件</option></select></label>
    <div class="btn-row"><button class="btn primary" onclick="doIntake()">入库登记</button></div>
    <div id="intakeResult"></div>`;
  $("inWaybill").onkeydown = (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      $("inPhone").focus();
    }
  };
  /* 包裹查询 */
  $("tab-parcels").innerHTML = `
    <label>关键字（运单号或完整取件码）<input id="searchKw" autocomplete="off" placeholder="留空查全部"></label>
    <div class="btn-row"><button class="btn primary" onclick="doSearch()">查询</button></div>
    <div id="searchResult"></div>`;
  /* 核销（员工代操作：输入包裹 ID 与凭证） */
  $("tab-staffCheckout").innerHTML = `
    <label>包裹 ID<input id="ckParcel" placeholder="从包裹查询中选择或扫描包裹 ID"></label>
    <label>凭证（取件码 / 代取动态码）<input id="ckCredential" type="password" autocomplete="off"></label>
    <label>凭证类型<select id="ckType"><option value="PERSONAL">本人取件码</option><option value="AUTHORIZATION">代取授权码</option></select></label>
    <div class="btn-row"><button class="btn primary" onclick="doCheckout()">核销出库</button></div>
    <div id="checkoutResult"></div>`;
  /* 滞留 */
  const od = await api("GET", "/overdue?size=100");
  $("tab-overdue").innerHTML = `<div class="btn-row"><button class="btn primary" onclick="refreshOverdue()">刷新</button></div>
    <div id="overdueList">${od.data.items.map((p) => `<div class="list-item">
      <input type="checkbox" class="od-check" value="${esc(p.parcelId)}">
      <span class="badge orange">${p.overdueDays > 0 ? "超期 " + p.overdueDays + " 天" : "临期"}</span>
      <h4>${esc(p.waybillNo)}</h4><p>${esc(p.locationHint || "-")} · 收件人 ${esc(p.recipientPhoneMasked)}</p></div>`).join("") || '<p class="muted">暂无滞留/临期包裹</p>'}</div>
    <div class="btn-row"><button class="btn primary" onclick="doRemind()">批量催取</button>
    <button class="btn danger" onclick="doReturn()">登记退回</button></div>`;
  /* 申诉处理 */
  const ap = await api("GET", "/appeals?size=50");
  $("tab-appealManage").innerHTML = ap.data.items.map((t) => `<div class="list-item">
      <span class="badge orange">${esc(t.status)}</span><h4>${esc(t.ticketNo)} · ${esc(t.type)}</h4><p>${esc(t.description)}</p>
      ${t.status === "PENDING" ? `<button class="btn sm primary" onclick="doAccept('${esc(t.ticketId)}')">受理</button>` : ""}
      ${t.status === "PROCESSING" ? `<input id="conc-${esc(t.ticketId)}" placeholder="处理结论"><button class="btn sm" onclick="doConclude('${esc(t.ticketId)}')">写结论</button> <button class="btn sm" onclick="doClose('${esc(t.ticketId)}')">关闭</button>` : ""}
      ${t.status === "TO_CONFIRM" ? `<button class="btn sm primary" onclick="doClose('${esc(t.ticketId)}')">关闭办结</button>` : ""}
      ${t.conclusion ? `<p>结论：${esc(t.conclusion)}</p>` : ""}
    </div>`).join("") || '<p class="muted">暂无申诉工单</p>';
  /* 异常台账 */
  const ex = await api("GET", "/exceptions?size=100");
  const exRows = ex.data.items.map((e) => `<div class="list-item">
      <span class="badge orange">${esc(EX_TYPE_CN[e.exceptionType] || e.exceptionType)}</span>
      <h4>${esc(e.parcelId)}</h4>
      <p>措施：${esc(e.measures || "-")} · 结果：${esc(e.result || "待处理")}</p>
      ${e.result ? "" : `<input id="exres-${esc(e.exceptionId)}" placeholder="处理结果"><button class="btn sm primary" onclick="doUpdateException('${esc(e.exceptionId)}')">更新结果</button>`}
      <p class="muted small">登记 ${esc((e.occurredAt || "").replace("T", " ").slice(0, 16))} · 经办人 ${esc(e.operatorId)}</p>
    </div>`).join("") || '<p class="muted">暂无异常记录</p>';
  $("tab-exceptionLedger").innerHTML = `
    <h4>登记异常件</h4>
    <label>包裹 ID<input id="exParcel" placeholder="从包裹查询中获取"></label>
    <label>异常类型<select id="exType">
      <option value="WRONG_PICKUP">错取</option><option value="MISSED_SCAN">漏扫</option>
      <option value="DAMAGED">破损</option><option value="LOST">丢失</option></select></label>
    <label>涉及凭证<input id="exCredential" placeholder="取件码/授权单号，可留空"></label>
    <label>处理措施<input id="exMeasures" placeholder="如：调监控定位"></label>
    <label>处理结果<input id="exResult" placeholder="找回/赔偿/退回，可稍后补录"></label>
    <div class="btn-row"><button class="btn primary" onclick="doCreateException()">登记</button>
    <button class="btn" onclick="refreshExceptionTab()">刷新</button>
    <button class="btn" onclick="downloadExceptions()">导出 CSV</button></div>
    <div id="exCreateMsg"></div>
    <h4>异常台账</h4><div id="exceptionList">${exRows}</div>`;
  /* 站长 */
  if (me.roles.includes("manager")) {
    const st = await api("GET", "/dashboard/staff");
    $("managerSchedule").innerHTML = `
      <h4>员工统计（今日/本周）</h4>
      <table><tr><th>员工</th><th>入库</th><th>核销</th><th>异常登记</th></tr>
      ${st.data.items.map((s) => `<tr><td>${esc(s.displayName)}</td><td>${s.today.inbound}/${s.week.inbound}</td><td>${s.today.outbound}/${s.week.outbound}</td><td>${s.today.exception}/${s.week.exception}</td></tr>`).join("")}</table>
      <h4 style="margin-top:12px">排班</h4>
      <label>员工<select id="shiftStaff">${st.data.items.map((s) => `<option value="${esc(s.staffId)}">${esc(s.displayName)}</option>`).join("")}</select></label>
      <label>日期<input id="shiftDate" type="date"></label>
      <label>时段<input id="shiftSlot" placeholder="如 早班 8:00-12:00"></label>
      <label>岗位<input id="shiftPost" placeholder="如 入库/核销/咨询"></label>
      <div class="btn-row"><button class="btn primary" onclick="doShift()">新增排班</button></div>
      <div id="shiftList"></div>`;
    const sh = await api("GET", "/shifts?size=50");
    $("shiftList").innerHTML = sh.data.items.map((s) => `<div class="list-item"><span class="badge ${s.publishStatus === "PUBLISHED" ? "green" : "gray"}">${esc(s.publishStatus)}</span><h4>${esc(s.workDate)} ${esc(s.timeSlot)} · ${esc(s.post)}</h4>
      ${s.publishStatus === "DRAFT" ? `<button class="btn sm" onclick="doPublish('${esc(s.shiftId)}')">发布</button>` : ""}</div>`).join("") || '<p class="muted">暂无排班</p>';
  }
}

/* ---- 站长看板。只更新指标区域，避免重置排班及采样表单。 ---- */
let boardTimer, boardExpiry, boardRequest, boardData;
const boardTime = (value) => new Date(value).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false });

function boardVisible() {
  return me?.roles.includes("manager") && !document.hidden && !$("tab-managerOnly").classList.contains("hidden");
}

function syncDashboard() {
  clearTimeout(boardTimer);
  clearTimeout(boardExpiry);
  boardRequest?.abort();
  boardRequest = null;
  if (boardVisible()) refreshDashboard();
}
document.addEventListener("visibilitychange", syncDashboard);

function renderDashboard(d, failed = false) {
  clearTimeout(boardExpiry);
  const age = Date.now() - Date.parse(d.snapshotAt);
  const queueAge = Date.now() - Date.parse(d.queueObservedAt);
  const stale = failed || d.stale || age >= 60000;
  const hasQueue = d.queueEstimate != null && queueAge < 60000;
  const warnings = [];
  if (d.stockWarning) warnings.push(`在库量超过 ${d.stockThreshold} 件`);
  if (hasQueue && d.queueWarning) warnings.push(`排队人数超过 ${d.queueThreshold} 人`);
  $("boardTime").textContent = `数据更新于 ${boardTime(d.snapshotAt)} · 每 10 秒检查`;
  $("boardStatus").textContent = failed ? "刷新失败，保留上次数据，稍后自动重试" :
    stale ? "数据延迟已超过 1 分钟，请勿作为实时数据使用" : "";
  $("boardExport").disabled = stale;
  const card = (label, value, note, alert = false) =>
    `<div class="k${alert ? " peak" : ""}"><span>${esc(label)}</span><b>${esc(value ?? "暂无数据")}</b><small>${esc(note)}</small></div>`;
  $("boardMetrics").innerHTML =
    (warnings.length ? `<p class="board-warning" role="alert">${stale ? "上次快照" : "高峰预警"} · ${esc(warnings.join("，"))}</p>` : "") +
    `<div class="kpi">
      ${card("在库量", d.inStockCount, `预警阈值 ${d.stockThreshold} 件`, d.stockWarning)}
      ${card("排队人数", hasQueue ? d.queueEstimate : null, hasQueue ? `采样 ${boardTime(d.queueObservedAt).split(" ").pop()}` : `预警阈值 ${d.queueThreshold} 人`, hasQueue && d.queueWarning)}
      ${card("今日入库", d.todayInboundCount, "已登记包裹")}
      ${card("今日出库", d.todayOutboundCount, "核销成功")}
      ${card("滞留率", d.overdueRate == null ? null : (d.overdueRate * 100).toFixed(2) + "%", `滞留 ${d.overdueCount} 件 / 在库 ${d.inStockCount} 件`)}
      ${card("今日异常件数", d.exceptionCount, "今日新登记")}
    </div>`;
  const untilExpiry = Math.min(stale ? Infinity : 60000 - age, hasQueue ? 60000 - queueAge : Infinity);
  if (Number.isFinite(untilExpiry)) boardExpiry = setTimeout(() => renderDashboard(d, failed), untilExpiry + 1);
}

async function refreshDashboard() {
  if (!boardVisible()) return;
  clearTimeout(boardTimer);
  boardRequest?.abort();
  const request = new AbortController();
  boardRequest = request;
  const timeout = setTimeout(() => request.abort(), 8000);
  if (boardData) renderDashboard(boardData);
  else $("boardStatus").textContent = "正在读取运营数据…";
  try {
    const r = await api("GET", "/dashboard/metrics", null, {}, request.signal);
    if (boardRequest !== request) return;
    boardData = r.data;
    renderDashboard(boardData);
  } catch (e) {
    if (boardRequest !== request) return;
    if (boardData) renderDashboard(boardData, true);
    else $("boardStatus").textContent = "暂时无法读取运营数据，稍后自动重试";
  } finally {
    clearTimeout(timeout);
    if (boardRequest === request) {
      boardRequest = null;
      boardTimer = setTimeout(refreshDashboard, 10000);
    }
  }
}

$("queueForm").onsubmit = async (event) => {
  event.preventDefault();
  try {
    await api("POST", "/dashboard/queue", { queueCount: $("queueCount").valueAsNumber });
    $("queueCount").value = "";
    toast("已登记现场排队人数");
    refreshDashboard();
  } catch (e) { toast(e.message); }
};

function exportDashboard() {
  const d = boardData;
  if (!d || $("boardExport").disabled || Date.now() - Date.parse(d.snapshotAt) >= 60000) return;
  const queue = Date.now() - Date.parse(d.queueObservedAt) < 60000 ? d.queueEstimate : null;
  const csv = "快照时间(北京时间),在库量,今日入库,今日出库,滞留件数,滞留率,今日异常件数,排队人数\r\n" +
    [boardTime(d.snapshotAt), d.inStockCount, d.todayInboundCount, d.todayOutboundCount,
     d.overdueCount, (d.overdueRate * 100).toFixed(2) + "%", d.exceptionCount, queue].join(",");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
  link.download = "驿站运营汇总.csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

/* ---- 员工操作 ---- */
async function doIntake() {
  const sizeType = $("inSize").value;
  const waybillNo = $("inWaybill").value.trim(), recipientPhone = $("inPhone").value.trim();
  const company = $("inCompany").value.trim();
  if (!waybillNo || !/^1[3-9]\d{9}$/.test(recipientPhone)) return toast("请填写运单号和有效的收件人手机号");
  try {
    const rec = await api("GET", `/locations/recommendations?sizeType=${sizeType}`);
    if (!rec.data.length) throw new Error("暂无可用库位，尚未登记入库");
    const r = await api("POST", "/parcels", {
      waybillNo, company, recipientPhone, sizeType,
    });
    $("inPhone").value = "";
    const opts = rec.data.map((l) => `<option value="${esc(l.locationId)}">${esc(l.locationHint)}（余 ${l.capacity - l.occupancy}）</option>`).join("");
    $("intakeResult").innerHTML = `<div class="list-item"><h4>入库成功 · 待上架</h4><p>运单 ${esc(r.data.waybillNo)}</p>
      <label>选择库位<select id="shelveLoc">${opts}</select></label>
      <div class="btn-row"><button class="btn primary" onclick="doShelve('${esc(r.data.parcelId)}')">确认上架</button></div></div>`;
  } catch (e) { $("intakeResult").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

async function doShelve(parcelId) {
  try {
    const r = await api("POST", `/parcels/${parcelId}/shelve`, { locationId: $("shelveLoc").value });
    $("intakeResult").innerHTML = `<div class="list-item"><span class="badge green">已上架</span>
      <h4>${esc(r.data.waybillNo)}</h4><p>📌 ${esc(r.data.locationHint)}</p>
      <p>取件码：<span class="code">${esc(r.data.pickupCode)}</span></p></div>`;
    toast("上架成功，取件通知已进入发件箱");
  } catch (e) { toast(e.message); }
}

async function doSearch() {
  try {
    const kw = $("searchKw").value.trim();
    const r = await api("GET", `/parcels?keyword=${encodeURIComponent(kw)}`);
    $("searchKw").value = "";
    $("searchResult").innerHTML = r.data.items.map((p) =>
      parcelCard(p, true) + (["SHELVED", "OVERDUE"].includes(p.status)
        ? `<button class="btn sm" data-parcel="${esc(p.parcelId)}">选择此包裹核销</button>` : "")
    ).join("") || '<p class="muted">无结果</p>';
    $("searchResult").querySelectorAll("[data-parcel]").forEach((button) => {
      button.onclick = () => {
        $("ckParcel").value = button.dataset.parcel;
        $("ckCredential").value = "";
        $("checkoutResult").textContent = "";
        showStaffTab("staffCheckout");
        $("ckCredential").focus();
      };
    });
  } catch (e) { toast(e.message); }
}

async function doCheckout() {
  try {
    const parcelId = $("ckParcel").value.trim();
    const credential = $("ckCredential").value.trim();
    const credentialType = $("ckType").value;
    const sig = `${parcelId}|${credentialType}|${credential}`;
    const r = await api("POST", "/outbound/checkout",
      { parcelId, credentialType, credential },
      { "Idempotency-Key": checkoutKeyFor(sig) });
    pendingCheckout = null;
    $("ckCredential").value = "";
    $("checkoutResult").innerHTML = `<div class="list-item"><span class="badge green">出库成功</span><h4>${esc(r.data.message)}</h4></div>`;
    toast(r.data.message);
  } catch (e) { $("checkoutResult").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

async function refreshOverdue() { await refreshStaffTabs(); showStaffTab("overdue"); }

async function doRemind() {
  const ids = [...document.querySelectorAll(".od-check:checked")].map((c) => c.value);
  if (!ids.length) return toast("请先勾选包裹");
  const r = await api("POST", "/overdue/remind", { parcelIds: ids });
  toast(`${r.data.results.filter((x) => x.success).length} 件催取已发送`);
  refreshOverdue();
}

async function doReturn() {
  const ids = [...document.querySelectorAll(".od-check:checked")].map((c) => c.value);
  if (ids.length !== 1) return toast("请勾选 1 件登记退回");
  try {
    await api("POST", `/parcels/${ids[0]}/return`, { reason: "超期未取", carrier: "中通", handoverNo: "H" + Date.now() });
    toast("退回已登记"); refreshOverdue();
  } catch (e) { toast(e.message); }
}

async function refreshExceptionTab() { await refreshStaffTabs(); showStaffTab("exceptionLedger"); }

async function doCreateException() {
  try {
    const r = await api("POST", "/exceptions", {
      parcelId: $("exParcel").value.trim(), exceptionType: $("exType").value,
      relatedCredential: $("exCredential").value.trim() || null,
      measures: $("exMeasures").value.trim() || null, result: $("exResult").value.trim() || null,
    });
    toast(`异常已登记：${r.data.exceptionId}`);
    refreshExceptionTab();
  } catch (e) { $("exCreateMsg").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

async function doUpdateException(id) {
  const value = $(`exres-${id}`).value.trim();
  if (!value) return toast("请先填写处理结果");
  try {
    await api("PATCH", `/exceptions/${encodeURIComponent(id)}`, { result: value });
    toast("处理结果已更新");
    refreshExceptionTab();
  } catch (e) { toast(e.message); }
}

async function downloadExceptions() {
  const res = await fetch(`${API}/exceptions/export`, { headers: { Authorization: "Bearer " + token } });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    return toast(data.message || "导出失败");
  }
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url; a.download = "exceptions.csv"; a.click();
  URL.revokeObjectURL(url);
}

async function doAccept(id) { await api("POST", `/appeals/${id}/accept`); toast("已受理"); refreshStaffTabs(); showStaffTab("appealManage"); }
async function doConclude(id) { await api("POST", `/appeals/${id}/conclusion`, { conclusion: $(`conc-${id}`).value }); toast("结论已记录"); refreshStaffTabs(); showStaffTab("appealManage"); }
async function doClose(id) { await api("POST", `/appeals/${id}/close`, { conclusion: null }); toast("已关闭"); refreshStaffTabs(); showStaffTab("appealManage"); }

async function doShift() {
  try {
    await api("POST", "/shifts", { workDate: $("shiftDate").value, timeSlot: $("shiftSlot").value.trim(), staffId: $("shiftStaff").value, post: $("shiftPost").value.trim() });
    toast("排班已新增"); refreshStaffTabs(); showStaffTab("managerOnly");
  } catch (e) { toast(e.message); }
}
async function doPublish(id) { await api("POST", `/shifts/${id}/publish`); toast("已发布"); refreshStaffTabs(); showStaffTab("managerOnly"); }

/* ---- 启动 ---- */
bindTabs("studentTabs", showStudentTab);
bindTabs("staffTabs", showStaffTab);
if (token) {
  (async () => {
    try {
      const r = await api("GET", "/auth/me");
      me = r.data;
      enterApp();
    } catch (e) { localStorage.removeItem("cpsms_token"); $("view-login").classList.remove("hidden"); }
  })();
}
