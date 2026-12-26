const {chromium,devices}=require('playwright'),fs=require('fs'),http=require('http'),path=require('path');
// فحص الموقع في متصفح مع خادم وهمي: node tools/check_site.js payload.json مجلد_الصور
// payload.json ناتج site_publish.publish() وفيه خبران أحدهما بعنوان HTML والآخر برابط javascript:
const S=process.argv[3]+'/',R=require('path').join(__dirname,'../site/');
const payload=JSON.parse(fs.readFileSync(process.argv[2]));
const alertOn=payload.companies.find(c=>c.advice?.level==='good'&&c.advice.proven);payload.news=[...(payload.news??[]),{symbol:alertOn.symbol,company:alertOn.name,event:'نظامي',date:'2026-12-20',title:'خبر نظامي تجريبي',url:null}];
const T={'.html':'text/html','.js':'text/javascript','.css':'text/css'};
const srv=http.createServer((q,r)=>{const f=q.url==='/'?'index.html':q.url.slice(1);
 if(f==='config.js'){r.setHeader('content-type','text/javascript');return r.end('export const SUPABASE_URL="https://test.supabase.co";export const PUBLISHABLE_KEY="sb_publishable_x";');}
 if(!fs.existsSync(R+f)){r.statusCode=404;return r.end();} r.setHeader('content-type',T[path.extname(f)]);r.end(fs.readFileSync(R+f));}).listen(8099);
const ok=(n,c)=>{console.log(c?'ok  ':'FAIL',n);if(!c)process.exitCode=1};
(async()=>{const b=await chromium.launch();
 const mk=async(opt,mode={})=>{const c=await b.newContext(opt),p=await c.newPage();p.errs=[];p.calls=[];p.on('pageerror',e=>p.errs.push(''+e));p.on('console',m=>m.type()==='error'&&p.errs.push(m.text()));p.on('dialog',d=>{p.errs.push('DIALOG');d.dismiss()});
  await p.route('https://test.supabase.co/**',async r=>{const u=r.request().url();p.calls.push(u);const H={'access-control-allow-origin':'*','access-control-allow-headers':'*'};
   if(r.request().method()==='OPTIONS')return r.fulfill({status:200,headers:H});
   if(u.includes('grant_type=password')){const j=r.request().postDataJSON();return j.password==='good'?r.fulfill({status:200,headers:H,json:{access_token:'A',refresh_token:'R',expires_in:mode.exp??3600}}):r.fulfill({status:400,headers:H,json:{}});}
   if(u.includes('refresh_token'))return r.fulfill({status:mode.dead?400:200,headers:H,json:{access_token:'A2',refresh_token:'R2',expires_in:3600}});
   if(u.includes('site_snapshots'))return r.fulfill({status:mode.fail||200,headers:H,json:mode.empty?[]:[{payload}]});
   r.fulfill({status:204,headers:H});});return p;};
 const login=async(p,pw='good')=>{await p.goto('http://localhost:8099/');await p.fill('#email','a@b.c');await p.fill('#password',pw);await p.click('.primary');};
 let p=await mk({viewport:{width:1100,height:900}});await login(p,'bad');await p.waitForSelector('.error:not(:empty)');ok('wrong password shows message',(await p.textContent('.error')).includes('غير صحيحة'));ok('header hidden before login',!(await p.isVisible('#top')));
 p.errs=[];await p.fill('#password','good');await p.click('.primary');await p.waitForSelector('tbody tr');ok('21 rows',await p.locator('tbody tr').count()===21);
 ok('XSS title is text',(await p.locator('main img').count())===0&&(await p.textContent('main')).includes('<img src=x'));ok('javascript: link not a link',await p.locator('a',{hasText:'رابط غير آمن'}).count()===0);
 await p.screenshot({path:S+'s1.png',fullPage:true});
 await p.fill('input[type=search]','1150');ok('search',await p.locator('tbody tr').count()===1);await p.click('tbody a');await p.waitForSelector('figure');await p.screenshot({path:S+'s2.png',fullPage:true});
 await p.goto('http://localhost:8099/#/company/4011');await p.waitForTimeout(200);await p.screenshot({path:S+'s3.png',fullPage:true});
 await p.click('text=نسب الثقة');await p.waitForTimeout(100);await p.screenshot({path:S+'s4.png',fullPage:true});
 let bad=[];for(const c of payload.companies){await p.goto('http://localhost:8099/#/company/'+c.symbol);await p.waitForTimeout(30);const t=await p.textContent('main');if(!t.includes(c.name)||/NaN|undefined|null/.test(t)||(await p.innerHTML('main')).includes('NaN'))bad.push(c.symbol);}ok('all 21 company pages '+bad,!bad.length);
 // الأرباع القديمة وملف التحليل: يُحفظ من الصفحة، ولا يحوي المحفظة
 {const c=payload.companies.find(x=>x.history.annual?.some(y=>!y.ok));await p.goto('http://localhost:8099/#/company/'+c.symbol);await p.waitForSelector('#file');const t=await p.textContent('main');ok('20 quarters and annual check',t.includes('آخر 20 ربعًا')&&t.includes('طابق الرقم السنوي')&&t.includes('راجع الإفصاح'));ok('price date shown',t.includes('2026-12-24'));
  await p.click('text=أنا داخل');await p.fill('#cost','987654');await p.fill('#shares','123321');const [d]=await Promise.all([p.waitForEvent('download'),p.click('#file')]);const f=fs.readFileSync(await d.path(),'utf8');fs.writeFileSync(S+'file.txt',f);
  ok('file name and content',d.suggestedFilename().startsWith(c.symbol+'-')&&f.includes(c.name)&&f.includes('مصدر واحد')&&(f.match(/^\| 20\d\d-\d\d \| -?[\d.]+ \(/gm)??[]).length>=18);ok('file has no holdings',!/987654|123321/.test(f)&&!/undefined|NaN|null/.test(f));await p.click('text=لست داخلًا');await p.evaluate(()=>localStorage.removeItem('stock-monitor-holdings'));}
 // القرار: خارج السهم، ثم داخل بربح، ثم داخل بخسارة، ثم المحفظة
 const strong=payload.companies.find(c=>c.advice?.level==='good'&&c.advice.proven),weak=payload.companies.find(c=>c.advice?.level==='weak');
 await p.goto('http://localhost:8099/#/company/'+strong.symbol);await p.waitForSelector('.decision');ok('news alert beside decision',(await p.textContent('main section')).includes('خبر يحتاج انتباهك'));ok('entry decision',(await p.textContent('.decision')).includes('ادخل تدريجيًا'));
 await p.fill('#budget','30000');ok('tranches',(await p.textContent('main')).includes('كل ثلث'));
 ok('explains with numbers',/درجتها/.test(await p.textContent('main'))&&/المجموع/.test(await p.textContent('main')));for(const q of ['ما الذي يغيّره؟','ما أكبر خطر؟','هل أثق في النسبة؟']){await p.click('text='+q);const t=await p.locator('.ask + div').first().textContent();ok('answer '+q,t.length>40&&!/undefined|NaN|null/.test(t));}
 await p.click('text=أنا داخل');await p.fill('#cost',String(strong.price/1.2));await p.fill('#shares','100');ok('gain adds',(await p.textContent('.decision')).includes('الزيادة'));await p.screenshot({path:S+'s5.png',fullPage:true});
 await p.fill('#cost',String(strong.price/0.8));await p.click('text=ماذا فعلت؟');await p.fill('#why','<b>x</b>');await p.click('button:text-is("زدت")');ok('loss limit cuts',(await p.textContent('.decision')).includes('خفف النصف ولا تزد'));
 await p.goto('http://localhost:8099/#/company/'+weak.symbol);await p.click('text=أنا داخل');await p.fill('#cost',String(weak.price/1.2));ok('weak gain trims',(await p.textContent('.decision')).includes('خذ ربحًا'));
 await p.click('text=محفظتي');await p.waitForSelector('#limit');ok('portfolio lists both',await p.locator('main ul li .badge').count()===2);await p.click('text=كل قراراتي');const jt=await p.textContent('main');ok('journal kept as text',jt.includes('خالفته')&&jt.includes('<b>x</b>')&&!jt.includes('null'));await p.screenshot({path:S+'s6.png',fullPage:true});
 await p.selectOption('#limit','10');ok('limit saved',await p.evaluate(()=>JSON.parse(localStorage['stock-monitor-holdings']).limit)===10);
 ok('holdings never sent',!p.calls.some(u=>/cost|holding|shares/.test(u)));
 await p.evaluate(()=>{localStorage.removeItem('stock-monitor-holdings');localStorage.removeItem('stock-monitor-journal')});
 await p.goto('http://localhost:8099/#/company/9999');await p.waitForTimeout(50);ok('unknown company',(await p.textContent('h1')).includes('غير موجودة'));
 await p.reload();await p.waitForSelector('#logout:visible');ok('session survives reload',true);
 await p.click('#logout');await p.waitForSelector('#email');ok('logout clears token',await p.evaluate(()=>localStorage.length)===0&&p.calls.some(u=>u.includes('logout')));ok('no page errors '+p.errs,!p.errs.length);
 p=await mk({},{exp:10});await login(p);await p.waitForSelector('tbody tr');ok('expired token refreshed',p.calls.some(u=>u.includes('refresh_token')));
 p=await mk({},{exp:10,dead:1});await login(p);await p.waitForTimeout(400);ok('dead refresh returns to login',await p.isVisible('#email'));
 p=await mk({},{empty:1});await login(p);await p.waitForSelector('text=غير مفعّل');ok('non member sees no data + can log out',await p.isVisible('#logout'));
 p=await mk({},{fail:500});await login(p);await p.waitForSelector('text=تعذر تحميل');ok('server error message',true);
 for(const [n,o] of [['m1',{...devices['iPhone 13'],defaultBrowserType:undefined}],['m2',{...devices['iPhone 13'],defaultBrowserType:undefined,colorScheme:'dark'}]]){p=await mk(o);await login(p);await p.waitForSelector('tbody tr');ok(n+' no overflow list',await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));if(n==='m1')await p.screenshot({path:S+n+'a.png'});await p.goto('http://localhost:8099/#/company/1150');await p.waitForSelector('figure');ok(n+' no overflow company',await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await p.screenshot({path:S+n+'.png',fullPage:true});}
 await b.close();srv.close();})().catch(e=>{console.log('FAIL',e.message);process.exit(1)});
