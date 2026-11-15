const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const source=fs.readFileSync("static/js/main.js","utf8");
const start=source.indexOf('window.addEventListener("livingstay:auth", async function(){');
const end=source.indexOf("\nfunction updateFavCountLabel",start);
assert.ok(start>=0&&end>start);
async function check(auctionContext,activeTab,expected){
  let callback,options;
  const window={__openBuildingId:42,__auctionPanelContext:auctionContext,
    addEventListener:(name,fn)=>{callback=fn}};
  const context={
    window,
    document:{getElementById:()=>null,querySelector:()=>({dataset:{panel:activeTab}})},
    renderBuildingPanel:(id,opts)=>{options=opts},
    loadServerFavKeys:async()=>{},
  };
  vm.runInNewContext(source.slice(start,end),context);
  await callback();
  assert.equal(options.detailTab,expected);
}
(async()=>{
  let initialized=false;
  const sdkStart=source.indexOf("window.__onKakaoSdkLoad = function() {");
  const sdkEnd=source.indexOf('\ndocument.getElementById("btnSubmitCorrection")',sdkStart);
  const sdkContext={
    console,
    window:{__kakaoSdkLoaded:true,kakao:{maps:{}}},
    kakao:{maps:{load:callback=>callback()}},
    record:()=>{initialized=true},
  };
  vm.runInNewContext(
    'function initMap(){if(!moduleReady)throw new Error("SDK initialized before module state");record()}\n'+
    source.slice(sdkStart,sdkEnd)+'\nlet moduleReady=true;',
    sdkContext);
  await Promise.resolve();
  assert.equal(initialized,true,"Cached SDK initialization must wait for module state");
  await check({auctionId:12,initialTabApplied:false},"property","auctions");
  await check({auctionId:12,initialTabApplied:false,detailTab:"operations"},"property","operations");
  await check({auctionId:12,initialTabApplied:true},"operations","operations");
  await check(null,"property","property");
  console.log("PASS late auth retained pending auction tab and actual user-selected tabs");
})().catch(error=>{console.error(error);process.exitCode=1});
