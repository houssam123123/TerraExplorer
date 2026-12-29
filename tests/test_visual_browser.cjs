/* Optional Chromium integration test, local only. Run with existing Playwright.
   BROWSER_EXECUTABLE=/usr/bin/chromium node tests/test_visual_browser.cjs
   Screenshots optional: SCREENSHOT_DIR=/tmp/terra-preview */
const {chromium}=require("playwright");
const assert=require("node:assert/strict"),{spawn}=require("node:child_process"),path=require("node:path"),fs=require("node:fs");
const ROOT=path.resolve(__dirname,".."),PORT=18766,URL="http://127.0.0.1:"+PORT;
async function waitForServer(){
    for(let i=0;i<50;i++){try{if((await fetch(URL)).ok)return;}catch{}await new Promise(r=>setTimeout(r,100));}
    throw Error("Dashboard absent");
}
(async()=>{
    const server=spawn(process.env.PYTHON||"python",["pc/dashboard.py","--source","demo","--port",String(PORT)],{cwd:ROOT,stdio:"ignore"});
    let browser;
    try{
        await waitForServer();
        browser=await chromium.launch({headless:true,executablePath:process.env.BROWSER_EXECUTABLE||undefined,args:["--no-sandbox"]});
        const page=await browser.newPage({viewport:{width:1440,height:1050}});
        const errors=[],calls=[];
        page.on("pageerror",e=>errors.push(e.message));
        page.on("request",r=>{if(r.url().includes("/api/"))calls.push({url:r.url(),method:r.method()});});
        await page.clock.install();
        await page.goto(URL);
        await page.locator("#replay-session option").nth(1).waitFor({state:"attached"});
        assert.equal(await page.locator("#replay-session option").count(),2);
        assert.equal(await page.locator("#demo-banner").isVisible(),true);
        assert.match(await page.locator("#scan-freshness").textContent(),/Ancien/);
        assert.match(await page.locator("#freshness").textContent(),/Récent/);
        assert.match(await page.locator("#comparison-table").textContent(),/25\.4 °C/);
        assert.match(await page.locator("#comparison-table").textContent(),/— \(0\/4 scans\)/);
        assert.equal(await page.locator("#timeline-position").textContent(),"1 / 9");
        await page.locator("#next").click();
        assert.equal(await page.locator("#timeline-position").textContent(),"2 / 9");
        assert.equal(await page.locator("#event-temp").textContent(),"—");
        assert.equal(await page.locator("#event-echoes").textContent(),"11");
        await page.locator("#next").click();await page.locator("#next").click();
        assert.equal(await page.locator("#event-front").textContent(),"—");
        assert.match(await page.locator("#event-scan-note").textContent(),/Aucun nouveau balayage/);
        await page.locator("#next").click();
        assert.equal(await page.locator("#event-echoes").textContent(),"0");
        assert.match(await page.locator("#event-scan-note").textContent(),/Aucun écho valide/);
        await page.locator("#play").click();await page.clock.runFor(1000);
        assert.equal(await page.locator("#timeline-position").textContent(),"6 / 9");
        await page.locator("#play").click();
        assert.equal(calls.length,1,"UI interactions must not make remote reads");
        const values=await page.locator("#session-a option").evaluateAll(els=>els.map(e=>e.value));
        await page.locator("#session-b").selectOption(values[0]);
        assert.match(await page.locator("#compare-info").textContent(),/Deux sessions distinctes/);
        await page.locator("#session-b").selectOption(values[1]);
        assert.match(await page.locator("#compare-info").textContent(),/Même provenance/);
        const oldPos=await page.locator("#timeline-position").textContent();
        const payload=await (await fetch(URL+"/api/history")).json();
        // Intercept next browser read with a failed cloud/cache response. No AWS service.
        await page.route("**/api/history",r=>r.fulfill({contentType:"application/json",body:JSON.stringify({...payload,error:"Lecture impossible (OSError)"})}));
        await page.clock.fastForward(61000);
        await page.locator("#network-warning").waitFor({state:"visible"});
        assert.match(await page.locator("#network-warning").textContent(),/conservées en mémoire/);
        assert.equal(await page.locator("#link").textContent(),"Inconnu");
        assert.equal(await page.locator("#timeline-position").textContent(),oldPos);
        assert.equal(calls.length,2);
        assert.ok(calls.every(c=>c.method==="GET"&&c.url===URL+"/api/history"));
        // New page with zero records. No fictitious fallback in AWS source.
        const empty=await browser.newPage({viewport:{width:1024,height:768}});
        empty.on("pageerror",e=>errors.push(e.message));
        await empty.route("**/api/history",r=>r.fulfill({contentType:"application/json",body:JSON.stringify({source:"aws",robot_id:"r",simulated:false,records:[],read_at_ms:Date.now(),error:null,limit:50})}));
        await empty.goto(URL);
        await empty.waitForFunction(()=>document.querySelector("#window-info").textContent.includes("Aucune session à relire"));
        assert.equal(await empty.locator("#demo-banner").isVisible(),false);
        assert.equal(await empty.locator("#play").isDisabled(),true);
        assert.equal(await empty.locator("#temp").textContent(),"—");
        assert.match(await empty.locator("#compare-info").textContent(),/Deux sessions distinctes/);
        // Visual capture without injected error, in demo mode.
        if(process.env.SCREENSHOT_DIR){
            fs.mkdirSync(process.env.SCREENSHOT_DIR,{recursive:true});
            const visual=await browser.newPage({viewport:{width:1440,height:1050}});
            await visual.goto(URL);await visual.locator("#replay-session option").nth(1).waitFor({state:"attached"});
            await visual.locator("#scrub").fill("7");
            await visual.screenshot({path:path.join(process.env.SCREENSHOT_DIR,"desktop.png"),fullPage:true});
            await visual.setViewportSize({width:390,height:844});
            await visual.screenshot({path:path.join(process.env.SCREENSHOT_DIR,"mobile.png"),fullPage:true});
        }
        assert.deepEqual(errors,[]);console.log("Chromium: replay, absent values, comparison, offline cache, empty AWS fixture, read-only requests OK");
    }finally{if(browser)await browser.close();server.kill();}
})().catch(e=>{console.error(e);process.exitCode=1;});
