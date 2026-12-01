/* Offline real-HTML/JS regression. All API traffic is fixtures; no external writes. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
const {execFileSync} = require("node:child_process");
const {chromium} = require("playwright");
const root = path.resolve(__dirname, "..");
const pages = JSON.parse(execFileSync("python", ["-c", `
import json
from tests.test_search_support import SearchContentTest, shell_document
from search_support import apply_metadata, page_policy
from pathlib import Path
from werkzeug.datastructures import MultiDict
docs={"building":shell_document(SearchContentTest.record), "home":shell_document()}
for slug in ("transactions","auctions"):
    route="/learn/lodging-"+slug
    docs[slug]=apply_metadata(Path("static/learn-lodging-"+slug+".html").read_text(),
        "https://homenstay.com",page_policy(route,MultiDict()),route)
print(json.dumps(docs))
`], {cwd:root,encoding:"utf8",maxBuffer:2*1024*1024}));

let failHeader = false;
let delayHeader = false;
let pendingHeaders = [];
const writes = [];
const record = {
  id:91,building_id:91,building_name:"검증용 숙박건물",
  road_address:"서울특별시 테스트로 1",jibun_address:"서울특별시 테스트동 1",
  main_purps_nm:"숙박시설",use_apr_day:"2020-03-04",
  lodging_type:"생활",building_status:"완공",units:12,
  property_info:{building_name:"검증용 숙박건물",main_purps_nm:"숙박시설"},
  photos:[{url:"/fixture-photo.svg",source:"operator"}],
  detail_status:{running:false,stages:{title:{status:"ok"},zoning:{status:"empty"},inspection:{status:"empty"}}},
};
function send(res, data, status=200) {
  res.writeHead(status,{"content-type":"application/json"});res.end(JSON.stringify(data));
}
const server = http.createServer((req,res)=>{
  const url=new URL(req.url,"http://127.0.0.1");
  if(!["GET","HEAD"].includes(req.method)){writes.push(req.url);return send(res,{ok:false},405);}
  if(url.pathname==="/fixture-photo.svg"){
    res.writeHead(200,{"content-type":"image/svg+xml"});
    return res.end('<svg xmlns="http://www.w3.org/2000/svg" width="400" height="220"><path fill="#b4863f" d="M0 0h400v220H0z"/></svg>');
  }
  if(url.pathname.startsWith("/api/")){
    if(/^\/api\/building\/\d+$/.test(url.pathname)){
      const result={...record,property_info:{...record.property_info},id:Number(url.pathname.split("/").pop()),building_id:Number(url.pathname.split("/").pop())};
      if(result.id===92)result.building_name=result.property_info.building_name="두 번째 숙박건물";
      const reply=()=>send(res,failHeader?{ok:false}:result,failHeader?503:200);
      if(delayHeader)pendingHeaders.push(reply);else reply();return;
    }
    if(url.pathname.includes("region"))return send(res,{});
    if(url.pathname.includes("area-types"))return send(res,{items:[{sqm:25,ho_cnt:12}]});
    if(url.pathname.includes("photos"))return send(res,{ok:true,photos:record.photos});
    if(url.pathname.includes("/trend"))return send(res,{items:[],labels:[],counts:[],prices:[]});
    if(url.pathname.includes("platform-summary"))return send(res,{ok:true,buildings:100,transactions:100,lodgings:100});
    if(url.pathname.includes("/me"))return send(res,{ok:true,logged_in:false,user:null});
    return send(res,{ok:true,items:[],rows:[],data:[],total:0,count:0,buildings:0,
      transactions:0,lodgings:0,stats:{},counts:{},stages:{},partners:[],agents:[],
      operators:[],loan_consultants:[],lodging_operators:[],series:[],years:[],
      summary:{},by_type:{},by_sido:[],price_highs:[],most_traded:[]});
  }
  if(url.pathname.startsWith("/static/")){
    const target=path.join(root,url.pathname);
    if(!target.startsWith(path.join(root,"static")+path.sep)||!fs.existsSync(target)){res.writeHead(404);return res.end();}
    const ext=path.extname(target);
    res.writeHead(200,{"content-type":ext===".js"?"text/javascript":ext===".css"?"text/css":ext===".svg"?"image/svg+xml":"image/png"});
    return res.end(fs.readFileSync(target));
  }
  if(url.pathname==="/chart.js"){
    res.writeHead(200,{"content-type":"text/javascript"});
    return res.end(fs.readFileSync(path.join(root,"node_modules/chart.js/dist/chart.umd.js")));
  }
  const source=url.pathname.startsWith("/building/")?pages.building:
    url.pathname.endsWith("lodging-transactions")?pages.transactions:
    url.pathname.endsWith("lodging-auctions")?pages.auctions:pages.home;
  res.writeHead(200,{"content-type":"text/html; charset=utf-8"});
  res.end(source.replace("https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js","/chart.js"));
});

async function main(){
  await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
  const origin=`http://127.0.0.1:${server.address().port}`;
  const browser=await chromium.launch({
    executablePath:execFileSync("which",["chromium"],{encoding:"utf8"}).trim(),args:["--no-sandbox"]});
  try{
    for(const width of [390,1280]){
      const context=await browser.newContext({viewport:{width,height:900},locale:"ko-KR"});
      await context.route("**/*",route=>new URL(route.request().url()).origin===origin?
        route.continue():route.abort());
      const page=await context.newPage();
      const errors=[];page.on("pageerror",e=>errors.push(e.message));
      await context.addInitScript(()=>{
        const observer=new MutationObserver(()=>{
          const header=document.querySelector(".side-panel #bHeaderCard");
          if(header&&!window.__firstPublicHeader){window.__firstPublicHeader=header;observer.disconnect();}
        });
        observer.observe(document,{childList:true,subtree:true});
      });
      delayHeader=true;
      await page.goto(origin+"/building/91",{waitUntil:"domcontentloaded"});
      await page.waitForFunction(()=>window.__openBuildingId===91);
      assert.equal(await page.locator("#bBuildingTitle").innerText(),"검증용 숙박건물");
      assert.match(await page.locator("#bBldgInfoCard").innerText(),/2020-03-04/);
      assert.equal(await page.locator(".side-panel #bHeaderCard").count(),1);
      assert.ok(await page.evaluate(()=>window.__firstPublicHeader===document.getElementById("bHeaderCard")),
        "hydration keeps the initial header node instead of clearing it");
      delayHeader=false;pendingHeaders.splice(0).forEach(reply=>reply());
      await page.locator("#bTabProperty").waitFor({state:"visible"});
      if(await page.locator("#welcomeOverlay").isVisible())await page.locator("#welcomeClose").click();
      await page.locator("#bTabOperations").click();
      assert.ok(await page.locator("#bOperationsPanel").isVisible());
      await page.locator("#bTabProperty").click();
      assert.ok(await page.locator("#bPropertyPanel").isVisible());
      assert.ok(await page.locator("#bldPhotoWrap img").count()>0,"existing photos still render");
      await page.locator("#btnListingRequest").click();
      assert.ok(await page.locator("#authModal").isVisible(),"member action opens existing login");
      await page.locator("#authModalClose").click();
      await page.locator("#btnBackToList").click();
      assert.equal(new URL(page.url()).pathname,"/");
      assert.equal(await page.locator("#bBuildingTitle").count(),0,"back restores actual home, not SSR");
      await page.evaluate(()=>window.openBuildingDetail(92));
      await page.waitForFunction(()=>document.querySelector("#bBuildingTitle")?.textContent==="두 번째 숙박건물");
      await page.goBack();
      await page.waitForFunction(()=>!document.getElementById("bHeaderCard"));
      await page.goForward();
      await page.waitForFunction(()=>document.querySelector("#bBuildingTitle")?.textContent==="두 번째 숙박건물");
      assert.deepEqual(errors,[]);
      failHeader=true;
      await page.goto(origin+"/building/91");
      await page.waitForFunction(()=>document.querySelector("#bHeaderCard")?.textContent.includes("공개 기본정보는 유지"));
      assert.equal(await page.locator("#bBuildingTitle").innerText(),"검증용 숙박건물");
      assert.match(await page.locator("#bBldgInfoCard").innerText(),/2020-03-04/);
      failHeader=false;
      for(const slug of ["transactions","auctions"]){
        await page.goto(origin+"/learn/lodging-"+slug);
        assert.ok(await page.locator("article").isVisible());
        assert.ok(await page.locator("#siteHeader").isVisible());
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
        const anchors=await page.locator(".learn-toc a").evaluateAll(nodes=>nodes.map(n=>n.getAttribute("href")));
        for(const anchor of anchors)assert.equal(await page.locator(anchor).count(),1);
      }
      assert.deepEqual(errors,[]);
      await context.close();
      const nojs=await browser.newContext({javaScriptEnabled:false,viewport:{width,height:900}});
      await nojs.route("**/*",route=>new URL(route.request().url()).origin===origin?route.continue():route.abort());
      const raw=await nojs.newPage();await raw.goto(origin+"/building/91");
      assert.ok(await raw.locator("#bBuildingTitle").isVisible());
      assert.match(await raw.locator(".side-panel").innerText(),/숙박시설/);
      assert.match(await raw.locator(".side-panel").innerText(),/2020-03-04/);
      await raw.locator("#btnBackToList").click();
      assert.equal(new URL(raw.url()).pathname,"/");
      await nojs.close();
      console.log(`PASS ${width}px: SSR with/without JS, hydration, failures, photos, tabs, login and navigation; both educational pages`);
    }
    assert.deepEqual(writes,[],"No real or fixture write requests were allowed");
  }finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
}
main().catch(error=>{console.error(error);server.close();process.exitCode=1;});
