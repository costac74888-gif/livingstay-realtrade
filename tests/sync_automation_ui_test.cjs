/* Offline contract test for the actual signed-in panel renderer. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync("static/admin.html", "utf8");
const start = source.indexOf("    async function loadSyncAutomation() {");
const end = source.indexOf("\n    function showDataSync()", start);
assert.ok(start >= 0 && end > start);
const panel = {innerHTML:"",textContent:""};
let resolve;
const context = {
  document:{getElementById:()=>panel},
  escapeText:value=>String(value).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;"),
  formatDataSyncBoardTime:String,
  fetch: async()=>({ok:true,json:async()=>({
    ok:true,enabled:false,notice:"정규 수집",bundles:[
      {key:"daily",label:"실거래 매일 02:00",state:"partial",completed_stages:0,failed_stages:0,held_stages:2},
    ],stages:[
      {label:"<img onerror=bad>",cadence:"매주 수",state:"awaiting_approval",changed:0,error:"승인 필요"},
    ],
  })}),
};
vm.createContext(context);
vm.runInContext(source.slice(start,end),context);
(async()=>{
  await context.loadSyncAutomation();
  assert.match(panel.innerHTML,/예약 활성화 승인 대기/);
  assert.match(panel.innerHTML,/완료 0 · 실패 0 · 보류 2/);
  assert.match(panel.innerHTML,/원장 증감 0/);
  assert.match(panel.innerHTML,/&lt;img/);
  assert.doesNotMatch(panel.innerHTML,/<img onerror/);
  context.fetch=async()=>{throw Error("offline")};
  await context.loadSyncAutomation();
  assert.match(panel.textContent,/불러오지 못했습니다/);
  // Late responses cannot replace a panel after navigation.
  const oldHTML=panel.innerHTML;
  context.fetch=()=>new Promise(r=>resolve=r);
  const running=context.loadSyncAutomation();
  context.document.getElementById=()=>null;
  resolve({ok:true,json:async()=>({ok:true,bundles:[]})});
  await running;
  assert.equal(panel.innerHTML,oldHTML);
  console.log("PASS 예약 패널: 승인대기·0건·보류·HTML escaping·탭 이동 경합");
})().catch(error=>{console.error(error);process.exitCode=1});
