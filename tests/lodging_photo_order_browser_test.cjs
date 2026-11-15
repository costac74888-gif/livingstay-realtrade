/* Real gallery UI against an isolated fixture server, never the running app. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const {execFileSync} = require("node:child_process");
const {chromium} = require("playwright");

(async () => {
  let photos = [{id:1,url:"/photo.svg",is_primary:true},{id:2,url:"/photo.svg"}];
  let order = null;
  let failNext = false;
  const server = http.createServer((req,res) => {
    if (req.url === "/") return res.end(fs.readFileSync("static/lodging_operator_manage.html"));
    if (req.url === "/api/lodging-operator/me") {
      res.setHeader("Content-Type","application/json");
      return res.end(JSON.stringify({ok:true,item:{biz_name:"검사 시설",amenities:[],badges:[]}}));
    }
    if (req.url === "/api/lodging-operator/photos/reorder") {
      let data="";
      req.on("data",chunk=>data+=chunk);
      return req.on("end",()=>{
        order=JSON.parse(data).photo_ids;
        res.setHeader("Content-Type","application/json");
        if(failNext){failNext=false;res.statusCode=503;return res.end('{"ok":false,"message":"저장 실패"}')}
        photos=order.map(id=>photos.find(photo=>photo.id===id));
        res.end('{"ok":true}');
      });
    }
    if (req.url === "/api/lodging-operator/photos") {
      res.setHeader("Content-Type","application/json");
      return res.end(JSON.stringify({ok:true,items:photos}));
    }
    if (req.url === "/photo.svg") {
      res.setHeader("Content-Type","image/svg+xml");
      return res.end('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>');
    }
    res.end("");
  });
  await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
  const browser = await chromium.launch({
    executablePath:execFileSync("which",["chromium"],{encoding:"utf8"}).trim(),
    args:["--no-sandbox"],
  });
  try {
    const page=await browser.newPage();
    await page.goto(`http://127.0.0.1:${server.address().port}/`);
    await page.locator('[data-move="0"][data-direction="1"]').waitFor();
    await page.locator('[data-move="0"][data-direction="1"]').click();
    await page.waitForFunction(()=>document.querySelector(".gallery-item [data-delete]")?.dataset.delete==="2");
    assert.deepEqual(order,[2,1]);
    await page.reload();
    await page.waitForFunction(()=>document.querySelector(".gallery-item [data-delete]")?.dataset.delete==="2");
    failNext=true;
    await page.locator('[data-move="0"][data-direction="1"]').click();
    await page.getByText("저장 실패",{exact:true}).waitFor();
    assert.equal(await page.locator(".gallery-item [data-delete]").first().getAttribute("data-delete"),"2");
    assert.equal(await page.locator('[data-move="0"][data-direction="1"]').isEnabled(),true);
    assert.equal(await page.locator('[data-move="0"][data-direction="-1"]').isDisabled(),true);
    console.log("PASS photo order persisted after reload; failed save retained order and allowed retry");
  } finally {
    await browser.close();
    await new Promise(resolve=>server.close(resolve));
  }
})().catch(error=>{console.error(error);process.exitCode=1});
