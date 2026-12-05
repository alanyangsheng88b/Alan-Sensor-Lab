import cv2,numpy as np,time,json,hashlib,sys,resource
p=sys.argv[1]; cv2.setNumThreads(1)
n=cv2.dnn.readNetFromONNX(p)
x=np.linspace(-2,2,3*256*128,dtype=np.float32).reshape(1,3,256,128)
lat=[]
for i in range(7):
 t=time.perf_counter();n.setInput(x);y=n.forward();ms=(time.perf_counter()-t)*1000
 if i:lat.append(ms)
assert y.shape==(1,512) and np.isfinite(y).all() and np.linalg.norm(y)>0
x2=x.copy();x2[:,:,:,::2]=0;n.setInput(x2);y2=n.forward()
out={'opencv':cv2.__version__,'model_sha256':hashlib.sha256(open(p,'rb').read()).hexdigest(),'threads':1,'output_shape':list(y.shape),'finite':bool(np.isfinite(y).all()),'output_norm':float(np.linalg.norm(y)),'input_perturbation_embedding_l2':float(np.linalg.norm(y-y2)),'samples_ms':lat,'median_ms':float(np.median(lat)),'max_ms':max(lat),'process_maxrss':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'process_maxrss_unit':'bytes' if sys.platform=='darwin' else 'KiB','evidence_scope':'synthetic tensor actual forward; not human identity accuracy or live FPS'}
print(json.dumps(out,indent=2))
