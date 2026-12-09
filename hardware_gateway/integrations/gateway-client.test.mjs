import test from "node:test";
import assert from "node:assert/strict";
import {endpoint,commandValid} from "./gateway-client.mjs";
test("explicit WSS only",()=>{
  assert.equal(endpoint("wss://alan-rdk.local:8780/ws"),"wss://alan-rdk.local:8780/ws");
  for(const x of ["ws://alan-rdk.local/ws","wss://u:p@host/ws","wss://host/ws?token=x","wss://host/other"]) assert.throws(()=>endpoint(x));
});
test("only configured finite command range",()=>{
  const c={"esp32-demo":{"setpoint":[0,1]}};
  assert.ok(commandValid("esp32-demo","setpoint",.5,c));
  assert.ok(!commandValid("esp32-demo","setpoint",2,c));
  assert.ok(!commandValid("esp32-demo","setpoint",NaN,c));
  assert.ok(!commandValid("other","setpoint",.5,c));
  assert.ok(!commandValid("__proto__","setpoint",.5,c));
});
