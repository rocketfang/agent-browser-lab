'use strict';
const {spawn}=require('node:child_process');
const {createInterface}=require('node:readline');
const input=createInterface({input:process.stdin,terminal:false,crlfDelay:Infinity});
const emit=x=>process.stdout.write(JSON.stringify(x)+'\n');
class Pipe {
  constructor(c) {
    this.seq=0; this.waiter=null;
    const p=this.p=spawn(c.bin,c.args,{stdio:['ignore','ignore','ignore','pipe','pipe']});
    this.end=new Promise(resolve=>p.once('exit',resolve));
    let pending='';
    p.stdio[4].setEncoding('utf8');
    p.stdio[4].on('data',part=>{
      const packets=(pending+part).split('\0');pending=packets.pop();
      for(const packet of packets) {
        if(!packet)continue;
        const x=JSON.parse(packet);
        if(x.id && x.id===this.seq && this.waiter){
          const {resolve,reject}=this.waiter; this.waiter=null;
          if(x.error) reject(new Error(JSON.stringify(x.error))); else resolve(x.result);
        }
      }
    });
    p.on('exit',()=>{if(this.waiter)this.waiter.reject(Error('browser exited'))});
    p.on('error',e=>{if(this.waiter)this.waiter.reject(e)});
  }
  send(method,params={},sessionId=undefined) {
    const msg={id:++this.seq,method,params,sessionId};
    return new Promise((resolve,reject)=>{
      this.waiter={resolve,reject};
      this.p.stdio[3].write(JSON.stringify(msg)+'\0');
    });
  }
  async start(){
    const {browserContextId}=await this.send('Target.createBrowserContext');
    const {targetId}=await this.send('Target.createTarget',{url:'about:blank',browserContextId});
    const {sessionId}=await this.send('Target.attachToTarget',{targetId,flatten:true});
    this.sid=sessionId;
  }
  async close(){
    try{await this.send('Browser.close')}catch{}
    await this.end;
  }
}
const mouse=[
 {type:'mouseMoved',x:96,y:34,button:'none',buttons:0},
 {type:'mousePressed',x:96,y:34,button:'left',buttons:1,clickCount:1},
 {type:'mouseReleased',x:96,y:34,button:'left',buttons:0,clickCount:1}
];
async function main(){
 let c,close,page,ev,click;
 try {
   for await(const line of input){
     const a=JSON.parse(line);
     if(!c){
       c=a;
       let send;
       if(c.mode==='node'){
         const pipe=new Pipe(c);close=()=>pipe.close();
         await pipe.start();
         send=(k,v)=>pipe.send(k,v,pipe.sid);
       }else{
         const {chromium}=require('playwright');
         const browser=await chromium.launch({executablePath:c.bin,ignoreDefaultArgs:true,args:c.args,timeout:9000});
         close=()=>browser.close();
         const context=await browser.newContext({viewport:null});
         page=await context.newPage();
       }
       if(send){
         ev=async expression=>{
           const z=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
           if(z.exceptionDetails)throw Error('evaluation failed '+z.exceptionDetails.text);
           return z.result.value;
         };
         click=async()=>{for(const m of mouse)await send('Input.dispatchMouseEvent',m)};
       }else{
         ev=s=>page.evaluate(s);
         click=async()=>{await page.mouse.move(96,34);await page.mouse.down();await page.mouse.up()};
       }
       if(await ev(c.setup)!=='ready')throw Error('setup failed');
       emit('ready');
       continue;
     }
     if(a.close)break;
     if(a.version) {
       await click();
       await ev('('+c.barrier+')('+a.version+')');
     }
     emit(await ev('('+c.reads+')('+JSON.stringify(a.keys)+')'));
   }
 }finally{if(close)await close()}
}
main().catch(e=>{console.error(e.message.slice(0,600));process.exitCode=1;input.close()});
