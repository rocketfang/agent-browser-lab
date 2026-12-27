v=>new Promise((resolve,reject)=>{
 const root=document.getElementById('grid');
 const fresh=()=>Number(root.dataset.version)===v;
 if(fresh()){resolve(true);return}
 const watch=new MutationObserver(()=>{
   if(fresh()){watch.disconnect();clearTimeout(timer);resolve(true)}
 });
 const timer=setTimeout(()=>{watch.disconnect();reject(Error('stale revision'))},2000);
 watch.observe(root,{attributes:true,attributeFilter:['data-version']});
})
