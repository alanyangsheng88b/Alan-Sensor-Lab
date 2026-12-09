// Browser ES module. No localStorage, no credential logging, no remote relay.
export function endpoint(value) {
  const u=new URL(value);
  if(u.protocol!=="wss:"||u.pathname!=="/ws"||u.username||u.password||u.search||u.hash) throw Error("Use an explicit trusted WSS /ws endpoint");
  return u.href;
}
export function commandValid(device,signal,value,commands) {
  const name=/^[A-Za-z0-9_-]{1,48}$/;
  if(typeof device!=="string"||typeof signal!=="string"||!name.test(device)||!name.test(signal)||!Number.isFinite(value)) return false;
  if(!Object.hasOwn(commands||{},device)||!Object.hasOwn(commands[device]||{},signal)) return false;
  const limits=commands[device][signal];
  return Array.isArray(limits)&&limits.length===2&&limits.every(Number.isFinite)&&value>=limits[0]&&value<=limits[1];
}
export class AlanGatewayClient {
  #ws=null; #secret=""; #url=""; #timer=null; #tries=0; #ready=false; #stop=true; #snapshot=null;
  constructor({onState=()=>{},onSnapshot=()=>{},onResult=()=>{}}={}) {
    this.onState=onState; this.onSnapshot=onSnapshot; this.onResult=onResult;
  }
  connect(url,token) {
    const safe=endpoint(url);
    if(typeof token!=="string"||token.length<32) throw Error("Gateway token required");
    this.disconnect(); this.#url=safe; this.#secret=token; this.#stop=false; this.#tries=0; this.#open();
  }
  #open() {
    if(this.#stop) return;
    this.onState("connecting");
    const ws=new WebSocket(this.#url); this.#ws=ws;
    ws.onopen=()=>{if(this.#ws===ws)ws.send(this.#secret);};
    ws.onmessage=e=>{
      if(this.#ws!==ws||typeof e.data!=="string")return;
      let d; try{d=JSON.parse(e.data);}catch{return;}
      if(d.type==="ready"){this.#ready=true;this.#tries=0;this.onState("ready");}
      else if(this.#ready&&d.type==="snapshot"){this.#snapshot=d;this.onSnapshot(d);}
      else if(this.#ready&&d.type==="result"){this.onResult(d);}
    };
    ws.onclose=e=>{
      if(this.#ws!==ws)return;
      this.#ready=false;this.#snapshot=null;this.onSnapshot(null);
      if(e.code===1008){this.#stop=true;this.#secret="";this.onState("authentication_failed");return;}
      this.onState("disconnected");
      if(!this.#stop)this.#timer=setTimeout(()=>this.#open(),Math.min(30000,1000*2**Math.min(this.#tries++,5)));
    };
    ws.onerror=()=>{if(this.#ws===ws)this.onState("connection_error");};
  }
  command(device,signal,value) {
    if(!this.#ready||!this.#snapshot?.broker||this.#ws?.readyState!==WebSocket.OPEN||
       !commandValid(device,signal,value,this.#snapshot.commands)) throw Error("Command not authorized or gateway offline");
    this.#ws.send(JSON.stringify({type:"command",device,signal,value}));
  }
  disconnect() {
    this.#stop=true;clearTimeout(this.#timer);this.#secret="";this.#ready=false;this.#snapshot=null;
    const old=this.#ws;this.#ws=null;if(old)old.close();
    this.onSnapshot(null);this.onState("disconnected");
  }
}
