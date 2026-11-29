/* Real-browser Google Maps photo flow; start the isolated mock server first. */
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const {chromium}=require(process.env.KAPPY_PLAYWRIGHT_MODULE || 'playwright');
const base=process.env.KAPPY_TEST_URL || 'http://127.0.0.1:8765';
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jA6sAAAAASUVORK5CYII=', 'base64');
(async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.KAPPY_CHROMIUM || chromium.executablePath()});
  try{
    const page=await browser.newPage({viewport:{width:1360,height:1000},acceptDownloads:true});
    let cards=0,requested=0;
    const unexpected=[];
    const pageErrors=[];
    page.on('pageerror',error=>pageErrors.push(error.message));
    page.on('request', req=>{if(new URL(req.url()).pathname==='/api/google-photos')requested++;});
    await page.route('**/*',async route=>{
      const u=new URL(route.request().url());
      if(u.origin===base)return route.continue();
      if(u.hostname==='lh3.googleusercontent.com'){
        cards++;
        return route.fulfill({status:200,contentType:'image/png',body:png,headers:{'Cache-Control':'no-store'}});
      }
      unexpected.push(u.hostname);return route.abort();
    });
    await page.goto(base);
    if (process.env.KAPPY_TEST_PASSWORD) {
      await page.locator('#username').fill(process.env.KAPPY_TEST_USERNAME);
      await page.locator('#password').fill(process.env.KAPPY_TEST_PASSWORD);
      await page.getByRole('button',{name:'Sign in',exact:true}).click();
      await page.waitForURL(base+'/');
    }
    await page.getByText('Demo data',{exact:true}).waitFor();
    await page.locator('#inputs').fill('WAT Chocolate');
    await page.locator('#submit-button').click();
    await page.getByText('Choose branch',{exact:true}).waitFor();
    assert.equal(await page.getByRole('button',{name:'Load Google Maps photos'}).count(),0);
    await page.locator('.candidate-button').filter({hasText:'BKK1'}).click();
    await page.getByRole('button',{name:'Load Google Maps photos'}).waitFor();
    assert.equal(requested,0);
    await page.getByRole('button',{name:'Load Google Maps photos'}).click();
    await page.getByText('Sample Photographer').waitFor();
    const source=page.getByRole('link',{name:'View this photo on Google Maps',exact:false});
    assert.equal(await source.getAttribute('href'),'https://www.google.com/maps/photos/1');
    await page.waitForFunction(()=>document.querySelector('.google-photo')?.naturalWidth===1);
    assert.equal(requested,1);assert.equal(cards,2);
    const exp=page.waitForEvent('download');
    await page.locator('#export-json').click();
    const fname=await (await exp).path();
    const json=await fs.readFile(fname,'utf8');
    assert.ok(!json.includes('demo-photo')&&!json.includes('Sample Photographer')&&!json.includes('test-simulated-places-secret-key'));
    await page.getByRole('button',{name:'Hide photos'}).click();
    assert.equal(await page.locator('.google-photo').count(),0);
    await page.setViewportSize({width:390,height:844});
    await page.locator('#inputs').fill('WILD Phnom Penh');
    await page.locator('#submit-button').click();
    await page.getByRole('heading',{name:'WILD Phnom Penh',exact:true}).waitFor();
    await page.getByRole('button',{name:'Load Google Maps photos'}).click();
    await page.getByText('Google Maps did not return one exact branch',{exact:false}).waitFor();
    assert.equal(await page.locator('.google-photo').count(),0);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    assert.deepEqual(unexpected,[]);
    assert.deepEqual(pageErrors,[]);
    console.log('Google Maps photos browser flow passed: ambiguity, exact branch, opt-in, image, attribution, source, export exclusion, mobile fallback.');
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
