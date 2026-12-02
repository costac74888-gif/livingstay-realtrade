/* Real header/auth, fake account only. No external traffic or account writes. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const {execFileSync} = require("node:child_process");
const {chromium} = require("playwright");
const longName = "아주긴상호를사용하는숙박시설전문공인중개사사무소".repeat(4);
(async () => {
  const browser = await chromium.launch({
    executablePath: execFileSync("which", ["chromium"], {encoding:"utf8"}).trim(),
    args:["--no-sandbox"]
  });
  try {
    const page = await browser.newPage();
    let loggedIn = true;
    const writes = [];
    await page.route("**/*", route => {
      const req = route.request(), url = new URL(req.url());
      if (req.method() !== "GET") { writes.push(req.url()); return route.abort(); }
      if (url.pathname === "/") return route.fulfill({contentType:"text/html",body:
        '<!doctype html><meta charset="utf-8"><header id="siteHeader"></header>'});
      if (url.pathname.includes("/api/")) return route.fulfill({json:
        url.pathname.endsWith("/me") ? {ok:true,logged_in:loggedIn,...(loggedIn ? {
          id:1,name:longName,account_type:"agent",
          active_context:{id:"agent:1",role:"agent",business_name:longName},
          contexts:[{id:"user:1",role:"user"},{id:"agent:1",role:"agent",business_name:longName}]
        }:{})} : {ok:true,items:[],count:0,unread_count:0}});
      return route.abort();
    });
    for (const signedIn of [true,false]) {
      loggedIn = signedIn;
      for (const width of [390,768,1100,1280,1400,1560,1561,1920,2560]) {
        await page.setViewportSize({width,height:900});
        await page.goto("http://header.test/");
        await page.addStyleTag({content:fs.readFileSync("static/css/main.css","utf8")});
        await page.addScriptTag({content:fs.readFileSync("static/js/header.js","utf8")});
        await page.addScriptTag({content:fs.readFileSync("static/js/auth.js","utf8")});
        await page.waitForSelector(signedIn ? "#authLogoutBtn" : "#authLoginBtn", {state:"attached"});
        // Phone navigates to /menu by design; expose the shared dropdown styles
        // directly at that width, without replacing the navigation behavior.
        if (width <= 520) await page.locator("#headerMenu").evaluate(el=>el.classList.add("open"));
        else if (width <= 1560) await page.locator("#hamburgerBtn").click();
        const result = await page.evaluate(() => {
          const rect = s => document.querySelector(s).getBoundingClientRect();
          const header = rect("#siteHeader");
          const button = rect(document.querySelector("#authLogoutBtn") ? "#authLogoutBtn" : "#authLoginBtn");
          const context = document.querySelector(".auth-active-context");
          return {overflow:document.documentElement.scrollWidth > innerWidth,
            headerHeight:header.height,buttonHeight:button.height,
            buttonRight:button.right,
            contextHeight:context ? context.getBoundingClientRect().height : 0,
            title:context && context.title};
        });
        assert.equal(result.overflow,false,JSON.stringify({width,signedIn,result}));
        assert(result.headerHeight < 120,JSON.stringify({width,signedIn,result}));
        assert(result.buttonHeight < 60,JSON.stringify({width,signedIn,result}));
        assert(result.buttonRight <= width,JSON.stringify({width,signedIn,result}));
        if (signedIn) {
          assert(result.contextHeight < 35,JSON.stringify({width,result}));
          assert(result.title.includes(longName));
        }
        console.log("PASS",width,signedIn ? "long account":"signed out",result.headerHeight);
      }
    }
    assert.equal(writes.length,0);
  } finally { await browser.close(); }
})().catch(err=>{console.error(err);process.exit(1);});
