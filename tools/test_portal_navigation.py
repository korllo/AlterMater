"""Run real buyer, merchant and developer pages with fake users and devices, in isolated Chrome."""
import html
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_firmware_web import CHROME, WEB


FIXTURE = """
const A='02:00:00:00:00:01', B='02:00:00:00:00:02';
const devices=[{id:21,mac:A,name:'Desk A',fw:'tfx1-0.4.1'},{id:22,mac:B,name:'Desk B · North-east distribution facility front desk',fw:'tfx1-0.4.2'}];
const calls=[], names=['flip','analog','rings','minimal','modular','pixel'];
const nearby='02:00:00:00:00:42';
let approved=false;
let hold, resume, gate = path => new Promise(r=>{resume=r});
const account={id:9,name:'Buyer',company:'Studio',email:'buyer@example.invalid',devices};
const st={locale:'zh-CN',device:{...devices[1],page:'clock',page_layout:true,reminders:true},device_online:true,
  pages:{current:'clock',display_order:['clock','weather','todo']},face:'flip',faces:names.map(id=>({id,name:id})),
  settings:{brightness:55},location:{utc_offset:0},alarms:[],timers:[],todos:[],quiet:{},server_time:1800000000};
const markets={ok:true,range:'1D',settings:{chart:'line',layout:'list',clock_on_close:false,primary_symbol:''},
  watchlist:[{id:'MSFT',name:'Microsoft',kind:'equity'},{id:'XAU/USD',name:'Gold Spot',kind:'commodity'}],
  market:{symbols:[{id:'MSFT',price:102,pct:2,quality:'delayed',state:'OVERNIGHT',quote_ts:1800000000,
    source:'massive',series:[100,102],candles:[[1799999900,99,101,98,100],[1800000000,100,103,99,102]]}]}};
if (scenario.startsWith('english_')) {
  st.location={city:'上海',cc:'CN',utc_offset:28800};
  st.weather={city:'上海',text:'多云',temp:18};
  st.alert_region={mode:'auto'};
  st.alert_status={state:'outside'};
  if (scenario!=='english_gallery') st.pages.current=st.device.page='weather';
}
const painted=[];
const originalFillText=CanvasRenderingContext2D.prototype.fillText;
CanvasRenderingContext2D.prototype.fillText=function(value,...args){
  painted.push({id:this.canvas.id,text:String(value)});
  return originalFillText.call(this,value,...args);
};
const q=s=>document.querySelector(s), qa=s=>Array.from(document.querySelectorAll(s)), sleep=n=>new Promise(r=>setTimeout(r,n));
const wait=async(predicate,what)=>{for(let i=0;i<120;i++){if(predicate())return;await sleep(20)}throw Error('Timeout: '+what)};
const check=(value,msg)=>{if(!value)throw Error(msg)};
const change=el=>el.dispatchEvent(new Event('change',{bubbles:true}));
window.confirm=()=>true;
window.fetch=async(input,opts={})=>{
 const u=new URL(input,'http://fixture.invalid'),p=u.pathname, mac=u.searchParams.get('mac');
 const body=opts.body?JSON.parse(opts.body):null;calls.push({p,body,mac});
 if(hold===p){hold='';await gate()}
 let data={},status=200;
 if(p==='/api/v1/auth/me')data={authed:!scenario.includes('login'),is_admin:true,need_setup:scenario==='adminlogin',
   mail:scenario==='registerlogin',account:{id:9,role:'owner',email:account.email},merchant_views:['devices','accounts','settings']};
 else if(p==='/api/v1/portal/me')data={...account,devices:['bind','unpaired_examples'].includes(scenario)||(scenario==='bindsuccess'&&!new URLSearchParams(location.search).has('mac'))?[]:devices};
 else if(p==='/api/v1/admin/state')data=scenario==='bindsuccess'?{...st,device_online:false}:st;
 else if(p==='/api/v1/i18n'){
   const locale=u.searchParams.get('locale');
   data={web:{},device:locale==='zh-CN'?
     {locale,months:Array(12).fill('测试月'),weekdays_full:Array(7).fill('测试日')}:
     {locale,months:Array(12).fill('JAN'),weekdays_full:Array(7).fill('MON')}};
 }
 else if(p==='/api/v1/admin/firmware')data={firmware:{current:st.device.fw,status:'up_to_date',can_update:false}};
 else if(p==='/api/v1/admin/market/preferences'){
   if(body){
     Object.assign(markets,{...body,settings:{...markets.settings,...body.settings}});
   }
   data=markets;
 }
 else if(p==='/api/v1/admin/location'){
   st.location={city:body.city,country_name:'United States',cc:'US',utc_offset:-18000,updated:1800000000};
   st.offset_label='UTC−05:00'; data={location:st.location};
 }
 else if(p==='/api/v1/admin/weather/refresh'){
   st.weather={city:st.location.city,temp:64,unit:'F',updated:1800000001}; data={weather:st.weather};
 }
 else if(p==='/api/v1/admin/face')st.face=body.face;
 else if(p==='/api/v1/admin/pages')st.pages.display_order=body.display_order;
 else if(p==='/api/v1/admin/page')st.pages.current=st.device.page=body.page;
 else if(p==='/api/v1/admin/alarm'&&body.action==='add')st.alarms.push({id:11,...body});
 else if(p==='/api/v1/admin/alarm')st.alarms=[];
 else if(p==='/api/v1/portal/profile')Object.assign(account,body);
 else if(p==='/api/v1/portal/devices/placement')data={ok:true,placement_note:body.placement_note.trim()};
 else if(p==='/api/v1/portal/devices/name')data={ok:true,name:body.name.trim()};
 else if(p==='/api/v1/portal/agent-link')data={ok:true,linked:body?.action==='create',
   token:body?.action==='create'?'temporary-pairing-token':undefined};
 else if(p==='/api/v1/portal/desktop-agent'){
   if(body?.action==='approve')approved=true;
   data={ok:true,request_state:approved?'paired':'pending',linked:approved,online:approved,state:'waiting',has_recent_events:false,
         displays:[{...devices[1],nearby:true}],unbound:[{mac:nearby}]};
 }
 else if(p==='/api/v1/portal/bind'&&scenario==='bindsuccess')data={ok:true,device:devices[1]};
 else if(p==='/api/v1/portal/bind'){status=400;data={ok:false,error:'This pairing code is invalid or has already been used.'};}
 else if(p==='/api/v1/mch/device-options')data={items:devices};
 else if(p==='/api/v1/mch/meta')data={plans:{}};
 else if(p==='/api/v1/mch/devices'||p==='/api/v1/mch/accounts')data={items:[],total:0,page:1,size:12};
 else if(p==='/api/v1/auth/setup-admin'){status=403;data={error:'Set up the first administrator on the server itself.'};}
 else if(p==='/api/v1/auth/login'){status=401;data={error:'The email or password is incorrect.'};}
 else if(p==='/api/v1/auth/send-code')data={ok:true,sent:true};
 else if(p==='/api/v1/auth/register'){status=400;data={error:'The verification code is incorrect.'};}
 else throw Error('Unexpected fixture request '+p);
 return new Response(JSON.stringify(data),{status});
};
"""

CASES = {
    'english_buyer': ('portal/index.html', '?mac=02:00:00:00:00:02#device', """
      await wait(()=>painted.some(x=>x.id==='cv'&&x.text==='Partly cloudy'),'English weather preview');
      check(painted.some(x=>x.id==='cv'&&x.text==='Shanghai'),'English preview city');
      check(painted.every(x=>!/[\u3400-\u9fff]/.test(x.text)),'preview labels contain no Han');
      location.hash='#prefs';await wait(()=>q('#cityGo'),'preferences');
      check(q('#view').textContent.includes('Shanghai'),'English city in preferences');
      check(q('#lang [data-k="zh-CN"]').classList.contains('on'),'physical language setting preserved');
      location.hash='#chime';await wait(()=>q('#alertSummary')?.textContent.includes('Shanghai'),'English alert region');
    """),
    'english_developer': ('dev/index.html', '?mac=02:00:00:00:00:02', """
      await wait(()=>painted.some(x=>x.id==='deviceCanvas'&&x.text==='Partly cloudy'),'English developer preview');
      check(q('#tzLabel').textContent.includes('Shanghai'),'English city in developer settings');
      check(painted.every(x=>!/[\u3400-\u9fff]/.test(x.text)),'developer preview labels contain no Han');
    """),
    'english_gallery': ('dev/faces.html', '?mac=02:00:00:00:00:02', """
      await wait(()=>qa('#grid canvas').length===6,'clock face gallery');
      check(painted.some(x=>x.text==='Shanghai'),'gallery city rendered');
      check(painted.every(x=>!/[\u3400-\u9fff]/.test(x.text)),'gallery preview labels contain no Han');
    """),
    'registerlogin': ('portal/login.html', '?mode=register', """
      await wait(()=>!q('.code').hidden,'mail registration');
      check(q('#code').autocomplete==='one-time-code'&&q('#code').required,'one-time-code field');
      q('#email').value='buyer@example.invalid';q('#sendCode').click();
      await wait(()=>q('#msg').textContent.includes('Check your inbox'),'test email');
      check(q('#sendCode').disabled,'cooldown');
      q('#password').value='example-password';q('#showPassword').click();
      check(q('#password').type==='text','password can be reviewed');
      q('#code').value='999999';q('#form').requestSubmit();
      await wait(()=>q('#msg').textContent==='The verification code is incorrect.','bad code clearly shown');
      q('[data-t="login"]').click();q('#toReset').click();
      check(q('#password').type==='password'&&q('#code').value===''&&!q('.code').hidden&&!q('#sendCode').disabled,'reset separate from registration');
      check(document.documentElement.scrollWidth<=innerWidth+1,'registration fits viewport');
    """),
    'buyer_menu': ('portal/index.html', '?mac=02:00:00:00:00:02#device', """
      await wait(()=>q('#cv'),'overview');
      const menu=q('#mobileMenu');
      for(const [view,selector] of [['device','#cv'],['display','#savePages'],['content','#alarmForm'],
        ['prefs','#view .pref-row'],['chime','#alertForm'],['markets','#marketsPanel'],['profile','#pEmail'],['security','#pwForm'],
        ['plan','.plan-hero'],['feedback','#fbDev'],['help','.faq-item']]){
        if(innerWidth<=820){
          check(!q('#nav').getClientRects().length,'menu closed on entry');
          menu.click();check(getComputedStyle(q('#nav')).display==='grid','mobile navigation visible');
        }
        const item=q('[data-view="'+view+'"]');check(item.getClientRects().length,'navigation target visible');
        item.click();await wait(()=>q(selector)&&item.getAttribute('aria-current')==='page',view);
        check(!q('#retryLoad'),view+' loaded');
        check(document.documentElement.scrollWidth<=innerWidth+1,view+' horizontally fits '+document.documentElement.scrollWidth);
      }
    """),
    'market_controls': ('portal/index.html', '?mac=02:00:00:00:00:02#markets', """
      await wait(()=>q('#marketWatchlist [data-market-symbol]'),'watchlist');
      const panel=q('#marketsPanel'), press=(kind,value)=>q('[data-market-'+kind+'="'+value+'"]');
      check(panel.textContent.includes('Delayed')&&panel.textContent.includes('Overnight'),'quote quality and session');
      press('range','30D').click();
      await wait(()=>press('range','30D').getAttribute('aria-pressed')==='true','30 day range');
      press('chart','candles').click();await wait(()=>qa('[data-market-candle]').length===2,'OHLC candles');
      press('layout','detail').click();await wait(()=>qa('[data-market-on-display]').length===1,'detail layout');
      q('[data-market-id="XAU/USD"][data-market-move="up"]').click();
      await wait(()=>q('[data-market-on-display]')?.dataset.marketOnDisplay==='XAU/USD','reordered display');
      check(calls.some(c=>c.body?.expected_watchlist?.join()==='MSFT,XAU/USD'&&c.body.watchlist[0].id==='XAU/USD'),'order verified on write');
      check(calls.filter(c=>c.p.startsWith('/api/v1/admin/market/')).every(c=>c.mac===B),'all market calls scoped');
      check(document.documentElement.scrollWidth<=innerWidth+1,'markets fits viewport');
    """),
    'controls': ('portal/index.html', '?mac=02:00:00:00:00:02#display', """
      await wait(()=>q('#savePages'),'display');check(document.documentElement.scrollWidth<=innerWidth+1,'no document overflow '+document.documentElement.scrollWidth);check(q('#targetDevice').value===B,'selected B');
      check(qa('#faces canvas').length===6&&qa('#faces canvas').every(c=>c.getContext('2d').getImageData(0,0,1,1).data[3]===255),'six faces rendered');
      const bounds=q('#savePages').getBoundingClientRect();check(bounds.left>=0&&bounds.right<=innerWidth,'save within real viewport');
      q('[data-f="minimal"]').click();await wait(()=>q('[data-f="minimal"][aria-pressed=true]'),'face persistence');
      q('#pageCatalog [data-page="timer"]').click();q('#savePages').click();
      await wait(()=>q('#pg [data-p="timer"]'),'saved page switch');
      check(calls.find(c=>c.p.endsWith('/pages')).body.expected_order.join()==='clock,weather,todo','prior order submitted');
      location.hash='#content';await wait(()=>q('#alarmForm'),'alarm form');
      q('#alarmTime').value='08:15';q('#alarmLabel').value='Desk reminder';q('#alarmForm').requestSubmit();
      await wait(()=>q('[data-alarm-remove]'),'alarm added');check(st.alarms[0].time==='08:15','alarm time');
      q('[data-alarm-remove]').click();await wait(()=>!q('[data-alarm-remove]'),'alarm removed');
      check(calls.filter(c=>c.p.startsWith('/api/v1/admin/')).every(c=>c.mac===B),'all requests scoped to B');
      location.hash='#profile';await wait(()=>q('#pEmail'),'profile');check(q('#pEmail').readOnly,'immutable login email');
      q('#pName').value='New name';q('#pSave').click();await wait(()=>account.name==='New name','profile saved');
      check(!('email' in calls.find(c=>c.p.endsWith('/profile')).body),'no login change submitted');
    """),
    'stale_buyer': ('portal/index.html', '?mac=removed#device', """
      await wait(()=>q('#view').textContent.includes('This device isn’t on your account'),'target missing');
      check(!q('#deviceFirmware')&&!calls.some(c=>c.p.startsWith('/api/v1/admin/')),'no fallback device controls');
      check(!q('#targetDevice').hidden&&q('#targetDevice').value==='','explicit selection required');
    """),
    'stale_dev': ('dev/index.html', '?mac=removed', """
      await wait(()=>q('#targetDevice').options.length===3,'developer selection');
      check(q('#targetDevice').value===''&&!calls.some(c=>c.p.startsWith('/api/v1/admin/')),'developer no fallback');
    """),
    'stale_gallery': ('dev/faces.html', '?mac=removed', """
      await wait(()=>q('#grid').textContent.includes('This device is no longer listed'),'gallery unavailable state');
      check(!calls.some(c=>c.p.startsWith('/api/v1/admin/')),'no other device preview');
    """),
    'bindsuccess': ('portal/index.html', '#chime', """
      if(!new URLSearchParams(location.search).has('mac')){
        await wait(()=>q('.example-banner a'),'example for customer with no device');
        q('.example-banner a').click();
        await wait(()=>q('#bindCode'),'pairing form');
        q('#bindCode').value='KQPM';q('#bindForm').requestSubmit();
        await new Promise(()=>{});
      }
      const step=n=>q('.coach-count')?.textContent.startsWith('Step '+n+' of');
      await wait(()=>step(1),'automatic time zone guide after binding');
      check(location.hash==='#prefs'&&q('#setupTimezone').classList.contains('setup-highlight'),'guide points to time zone');
      check(document.documentElement.scrollWidth<=innerWidth+1,'preferences with device selector and guide fit viewport');
      check(!q('#startSetup').hidden&&q('#targetDevice').value===B,'paired device selected');
      q('[data-coach="setting"]').click();check(document.activeElement===q('#city'),'time zone field reachable from guide');
      q('#city').value='New York';q('#cityForm').requestSubmit();
      await wait(()=>q('#setupTimezone .location-current').textContent.includes('New York'),'city saved');
      check(step(1),'guide stays visible while editing');
      q('[data-coach="next"]').click();await wait(()=>step(2),'weather guide');
      check(q('#setupWeather').classList.contains('setup-highlight'),'guide points to weather');
      q('#refreshWeather').click();await wait(()=>q('#setupWeather .location-current').textContent.includes('64 °F'),'weather refreshed');
      q('[data-coach="back"]').click();check(step(1),'back to time zone');
      q('[data-coach="next"]').click();q('[data-coach="next"]').click();
      await wait(()=>step(3)&&q('#pageLayoutEditor').classList.contains('setup-highlight'),'page layout guide');
      check(q('#setupCoach').getBoundingClientRect().right<=innerWidth,'guide fits viewport');
      q('[data-coach="next"]').click();check(!q('#setupCoach')&&!q('.setup-highlight'),'guide can complete');
      q('[data-view="device"]').click();await wait(()=>q('#deviceFirmware'),'bound overview');
      check(!q('#setupOffline').hidden&&q('.setup-help').textContent.includes('2.4 GHz'),'offline guidance remains');
      check(calls.filter(c=>c.p.startsWith('/api/v1/admin/')).every(c=>c.mac===B),'settings only use newly paired device');
      q('#startSetup').click();await wait(()=>step(1),'guide can be reopened');
      document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));
      check(!q('#setupCoach'),'keyboard dismisses guide');
    """),
    'unpaired_examples': ('portal/index.html', '#device', """
      await wait(()=>q('.example-hardware canvas'),'default display preview');
      check(q('#startSetup').hidden&&!q('#setupCoach'),'guide waits for pairing');
      check(painted.length>1,'sample clock drawn');
      for(const name of ['device','display','agent-lights','content','markets','prefs','chime']){
        location.hash=name;
        await wait(()=>q('[data-view="'+name+'"]').getAttribute('aria-current')==='page'&&q('.example-card'),'example '+name);
        const action=q('[data-pair-action]');action.click();
        check(q('#pairPrompt').open,'action asks to pair in '+name);
        q('#pairPrompt button').click();check(!q('#pairPrompt').open,'can keep browsing');
        check(document.documentElement.scrollWidth<=innerWidth+1,name+' example fits viewport');
      }
      check(!calls.some(c=>c.p.startsWith('/api/v1/admin/')||c.body),'sample controls send no device requests');
      q('[data-pair-action]').click();q('#promptPair').click();
      await wait(()=>q('#bindCode'),'modal takes buyer to pairing');
      check(!q('#pairPrompt').open,'pairing prompt dismissed');
      q('.nearby-link').click();
      await wait(()=>q('[data-bind-nearby]'),'first device can still be discovered using Windows relay');
    """),
    'late_buyer': ('portal/index.html', '?mac=02:00:00:00:00:02#display', """
      await wait(()=>q('[data-f="minimal"]'),'faces');hold='/api/v1/admin/face';
      q('[data-f="minimal"]').click();await wait(()=>resume,'face request');
      location.hash='#profile';await wait(()=>q('#pSave'),'new account view');resume();await sleep(150);
      check(q('#pSave')&&!q('#faces'),'profile must survive earlier device mutation');
    """),
    'device_name_and_relay': ('portal/index.html', '?mac=02:00:00:00:00:02#device', """
      await wait(()=>q('#deviceNameEditor'),'device name');
      const edit=q('#deviceNameEditor'); edit.open=true;
      edit.querySelector('input').value='Studio <B>'; edit.querySelector('form').requestSubmit();
      await wait(()=>q('#deviceOverviewName')?.textContent==='Studio <B>','saved name');
      check(qa('#targetDevice option')[1].textContent.includes('Studio <B>'),'selected device option renamed');
      check(calls.find(c=>c.p.endsWith('/devices/name')).body.device_id===22,'rename selected device only');
      q('#overviewAgentLight').click();
      await wait(()=>q('#agentLink'),'dedicated agent page');
      q('#agentLink').open=true;
      await wait(()=>!q('[data-link-create]').disabled,'relay status');
      q('[data-link-create]').click();
      await wait(()=>!q('[data-link-secret]').hidden,'pairing token is revealed');
      q('[data-link-revoke]').click();
      await wait(()=>q('[data-link-info]').textContent==='No desktop relay paired.','relay disconnected');
      check(q('[data-link-secret]').hidden,'old pairing token is removed from the screen');
      check(calls.filter(c=>c.p.endsWith('/agent-link')).every(c=>c.mac===B),'relay always targets selected device');
    """),
    'agent_display_page': ('portal/index.html', '?mac=02:00:00:00:00:02#display', """
      const checkbox=()=>q('input[data-page="agent"]');
      await wait(checkbox,'Agent Status Lights checkbox');
      check(!checkbox().checked&&checkbox().closest('label').textContent.includes('Agent Status Lights'),
        'named opt-in display page');
      check(q('#agentPageHint').textContent.includes('Needs you'),'full-screen page description');
      checkbox().click();
      for(let n=0;n<3;n++)q('#pageOrder [data-page="agent"][data-layout-action="up"]').click();
      check(q('#pageOrder li:first-child').textContent.includes('Agent Status Lights'),'Agent can be Home');
      q('#savePages').click();
      await wait(()=>q('#pg [data-p="agent"]'),'saved display switch');
      const save=calls.find(c=>c.p.endsWith('/pages'));
      check(save.mac===B&&save.body.display_order.join(',')==='agent,clock,weather,todo','saved order and device');
      q('#pg [data-p="agent"]').click();
      await wait(()=>q('#pg [data-p="agent"]').getAttribute('aria-pressed')==='true','Agent page selected');
      check(calls.find(c=>c.p.endsWith('/page')).body.page==='agent','firmware page identifier retained');
    """),
    'desktop_pairing': ('portal/index.html', '#agent-lights?request=fixture', """
      await wait(()=>q('[data-desktop-approve]')&&!q('[data-desktop-approve]').hidden,'browser approval');
      check(q('[data-view="agent-lights"]').getAttribute('aria-current')==='page','visible menu entry');
      q('[data-desktop-approve]').click();
      await wait(()=>q('[data-bind-nearby]'),'nearby devices after approval');
      check(q('[data-desktop-light]').dataset.agentState==='waiting','live waiting light');
      check(!q('[data-desktop-no-events]').hidden&&q('[data-desktop-hook-help]').textContent.includes('Settings'),'first event guidance');
      q('[data-bind-nearby]').click();
      check(q('#subtitle').textContent.includes(nearby),'new screen preselected');
      q('#bindCode').value='AB1234';q('#bindForm').requestSubmit();
      await wait(()=>calls.some(c=>c.p.endsWith('/bind')),'binding request');
      check(calls.find(c=>c.p.endsWith('/bind')).body.mac===nearby,'binding tied to discovered screen');
    """),
    'placement': ('portal/index.html', '?mac=02:00:00:00:00:02#device', """
      await wait(()=>q('.placement-editor'),'position control');
      const edit=q('.placement-editor'),field=edit.querySelector('input'),form=edit.querySelector('form');
      edit.open=true;field.value='Bedroom <B>';form.requestSubmit();
      await wait(()=>edit.querySelector('summary').textContent==='Bedroom <B>','note saved');
      const options=qa('#targetDevice option');check(!options[0].textContent.includes('Bedroom')&&options[1].textContent.includes('Bedroom <B>'),'only B renamed');
      edit.open=true;field.value='';form.requestSubmit();await wait(()=>edit.querySelector('summary').textContent==='Add placement note','note cleared');
      const writes=calls.filter(c=>c.p.endsWith('/devices/placement'));check(writes.length===2&&writes.every(c=>c.body.device_id===22)&&writes[1].body.expected_note==='Bedroom <B>','device and edit version');
    """),
    'bind': ('portal/index.html', '#pair', """
      await wait(()=>q('#bindGo'),'binding form');q('#bindCode').value='ab1234';hold='/api/v1/portal/bind';
      q('#bindGo').click();q('#bindGo').click();await wait(()=>resume,'binding request');
      check(q('#bindGo').disabled,'binding disabled while pending');
      check(calls.filter(c=>c.p.endsWith('/bind')).length===1,'single bind');
      resume();await wait(()=>!q('#bindGo').disabled&&q('#bindStatus').textContent.includes('invalid'),'can correct binding code');
      check(calls.find(c=>c.p.endsWith('/bind')).body.code==='AB1234','normalized binding code');
    """),
    'merchant': ('admin/index.html', '?mac=removed#settings', """
      await wait(()=>q('#settingsDevice'),'merchant settings');check(q('#settingsDevice').value===''&&!calls.some(c=>c.p.endsWith('/state')),'no other device selected');
      hold='/api/v1/mch/devices';location.hash='#devices';await wait(()=>resume,'device list request');
      location.hash='#accounts';await wait(()=>q('#accQ'),'merchant accounts');resume();await sleep(120);
      check(q('#accQ')&&!q('#devQ'),'slow device page did not replace accounts');
    """),
    'login': ('portal/login.html', '', """
      await wait(()=>q('#password').autocomplete==='current-password','login mode');check(q('#toReset').hidden,'no unusable email reset');
      q('[data-t="register"]').click();check(q('#password').autocomplete==='new-password','registration mode');
      q('[data-t="login"]').click();q('#email').value='buyer@example.invalid';q('#password').value='wrong-pass';
      q('#form').requestSubmit();await wait(()=>q('#msg').textContent==='The email or password is incorrect.','login error');
    """),
    'adminlogin': ('admin/login.html', '', """
      await wait(()=>!q('#confirmField').hidden,'first admin signup');
      check(q('#hint').textContent.includes('on the server'),'local bootstrap instruction');
      q('#password').value='example-secret';q('#confirm').value='example-secret';q('#form').requestSubmit();
      await wait(()=>q('#msg').textContent.includes('on the server'),'bootstrap rejected feedback');
    """),
}


class CustomerFlowsTest(unittest.TestCase):
    @unittest.skipUnless(Path(CHROME).is_file(), "set CHROME_BIN to run customer UI checks")
    def test_flows(self):
        for name, (relative, route, actions) in CASES.items():
            for width in (320, 390, 1200):
                with self.subTest(scenario=name, width=width), tempfile.TemporaryDirectory() as tmp:
                    entry = WEB / relative
                    page = entry.read_text(encoding='utf8')
                    def local(match):
                        attr, path = match.groups()
                        asset = WEB / path.lstrip('/') if path.startswith('/') else entry.parent / path
                        return attr + asset.as_uri() + '"'
                    page = re.sub(r'((?:src|href)=")([^"]+\.(?:js|css))(?:\?[^"]*)?"', local, page)
                    setup = f'<script>const scenario={json.dumps(name)};{FIXTURE}</script>'
                    test = ("<script>document.addEventListener('DOMContentLoaded',async()=>{try{"
                            + f"check(innerWidth==={width},'viewport '+innerWidth);"
                            + actions + ";parent.postMessage('PASS','*')"
                            + "}catch(e){parent.postMessage('FAIL '+e.stack,'*')}});</script>")
                    fixture = Path(tmp) / 'fixture.html'
                    fixture.write_text(page.replace('<head>', '<head>' + setup).replace('</body>', test + '</body>'), encoding='utf8')
                    shell = Path(tmp) / 'shell.html'
                    shell.write_text(f"""<output id="result">pending</output>
                        <script>addEventListener('message',e=>document.querySelector('output').textContent=e.data)</script>
                        <iframe style="width:{width}px;height:900px;border:0" src="{html.escape(fixture.as_uri()+route)}"></iframe>""", encoding='utf8')
                    args = [CHROME, '--headless=new', '--no-first-run', '--disable-background-networking', '--disable-gpu',
                            '--host-resolver-rules=MAP * ~NOTFOUND', '--user-data-dir=' + str(Path(tmp) / 'profile'),
                            '--virtual-time-budget=7000', '--dump-dom', shell.as_uri()]
                    run = subprocess.run(args, capture_output=True, encoding='utf8', errors='replace', timeout=35)
                    result = re.search(r'<output id="result">(.*?)</output>', run.stdout, re.S)
                    self.assertIsNotNone(result, run.stderr[-500:])
                    self.assertEqual(html.unescape(result[1]), 'PASS')


if __name__ == '__main__':
    unittest.main()

