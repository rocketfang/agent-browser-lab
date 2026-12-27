// Minimal sequential client for Chromium's documented debugging pipe.
// Use the system json-c header where installed.
#include <iostream>
#include <string>
#include <stdexcept>
#include <vector>
#include <memory>
#include <unistd.h>
#include <sys/wait.h>
#include <signal.h>
#include <fcntl.h>
#include <cerrno>
using namespace std;
#if __has_include(<json-c/json.h>)
#include <json-c/json.h>
#else
// Minimal declarations for hosts shipping the shared runtime only.
extern "C" {
struct json_object;
json_object* json_tokener_parse(const char*);
int json_object_put(json_object*);
json_object* json_object_object_get(const json_object*,const char*);
const char* json_object_get_string(json_object*);
int json_object_get_int(const json_object*);
size_t json_object_array_length(const json_object*);
json_object* json_object_array_get_idx(const json_object*,size_t);
json_object* json_object_new_string(const char*);
const char* json_object_to_json_string_ext(json_object*,int);
}
#endif
using J=json_object;
using Ptr=unique_ptr<J,decltype(&json_object_put)>;
Ptr parse(const string &s){
  Ptr v(json_tokener_parse(s.c_str()),json_object_put);
  if(!v)throw runtime_error("invalid message");
  return v;
}
J* get(J* v,const char* key) {return json_object_object_get(v,key);}
string val(J* v){if(!v)throw runtime_error("missing field");return json_object_get_string(v);}
string dump(J* v){return json_object_to_json_string_ext(v,0);}
string quote(const string& s) {
  Ptr v(json_object_new_string(s.c_str()),json_object_put);
  return dump(v.get());
}
class Chromium {
  int to,from,seq=0; pid_t pid;
  string pending,sid;
  string frame(){
    for(;;) {
      size_t n=pending.find('\0');
      if(n!=string::npos) {
        string line=pending.substr(0,n); pending.erase(0,n+1);
        if(line.empty())continue;
        return line;
      }
      char buf[16384];ssize_t count=read(from,buf,sizeof buf);
      if(count<0&&errno==EINTR)continue;
      if(count<=0)throw runtime_error("end of debugging pipe");
      pending.append(buf,count);
    }
  }
public:
  Chromium(J* c) {
    vector<string> words{val(get(c,"bin"))};
    J* args=get(c,"args");
    for(size_t i=0;i<json_object_array_length(args);i++)words.push_back(val(json_object_array_get_idx(args,i)));
    vector<char*> av;
    for(string& s:words)av.push_back(s.data());
    av.push_back(nullptr);
    int down[2],up[2];
    if(pipe(down)||pipe(up))throw runtime_error("cannot create pipe");
    pid=fork();if(pid<0)throw runtime_error("fork");
    if(pid==0){
      int nr=fcntl(down[0],F_DUPFD,12),nw=fcntl(up[1],F_DUPFD,12);
      for(int x:{down[0],down[1],up[0],up[1]})close(x);
      if(nr<0||nw<0||dup2(nr,3)<0||dup2(nw,4)<0)_exit(122);
      close(nr);close(nw);
      int nil=open("/dev/null",O_RDWR);
      for(int i=0;i<3;i++)dup2(nil,i);
      close(nil);
      execv(av[0],av.data());_exit(123);
    }
    to=down[1];from=up[0];close(down[0]);close(up[1]);
  }
  Ptr call(string method,string args="{}",bool attached=false) {
    string msg="{\"id\":"+to_string(++seq)+",\"method\":\""+method+"\",\"params\":"+args;
    if(attached)msg+=",\"sessionId\":"+quote(sid);
    msg+="}";msg.push_back('\0');
    size_t pos=0;
    while(pos<msg.size()){
      ssize_t n=write(to,msg.data()+pos,msg.size()-pos);
      if(n<0&&errno==EINTR)continue;
      if(n<=0)throw runtime_error("write failed");
      pos+=n;
    }
    for(;;){
      auto r=parse(frame());
      if(json_object_get_int(get(r.get(),"id"))!=seq)continue;
      if(get(r.get(),"error"))throw runtime_error("CDP "+method+" "+dump(get(r.get(),"error")));
      return r;
    }
  }
  void start(){
    auto ctx=call("Target.createBrowserContext");
    string bc=quote(val(get(get(ctx.get(),"result"),"browserContextId")));
    auto tgt=call("Target.createTarget","{\"url\":\"about:blank\",\"browserContextId\":"+bc+"}");
    string id=quote(val(get(get(tgt.get(),"result"),"targetId")));
    auto at=call("Target.attachToTarget","{\"targetId\":"+id+",\"flatten\":true}");
    sid=val(get(get(at.get(),"result"),"sessionId"));
  }
  string evaluate(const string& expr){
    auto r=call("Runtime.evaluate","{\"expression\":"+quote(expr)+",\"returnByValue\":true,\"awaitPromise\":true}",true);
    auto result=get(r.get(),"result");
    if(get(result,"exceptionDetails"))throw runtime_error("evaluation failed");
    J* v=get(get(result,"result"),"value");
    if(!v)throw runtime_error("empty result");
    return dump(v);
  }
  void click(){
    call("Input.dispatchMouseEvent",R"({"type":"mouseMoved","x":96,"y":34,"button":"none","buttons":0})",true);
    call("Input.dispatchMouseEvent",R"({"type":"mousePressed","x":96,"y":34,"button":"left","buttons":1,"clickCount":1})",true);
    call("Input.dispatchMouseEvent",R"({"type":"mouseReleased","x":96,"y":34,"button":"left","buttons":0,"clickCount":1})",true);
  }
  ~Chromium(){
    try{call("Browser.close");}catch(...){}
    close(to);close(from);int status=0;
    while(waitpid(pid,&status,0)<0&&errno==EINTR){}
  }
};
int main(){
 try{
   signal(SIGPIPE,SIG_IGN);
   string line;
   if(!getline(cin,line))return 1;
   auto config=parse(line);J* c=config.get();
   Chromium engine(c);engine.start();
   if(engine.evaluate(val(get(c,"setup")))!="\"ready\"")throw runtime_error("setup failed");
   cout<<"\"ready\""<<endl;
   string reads=val(get(c,"reads")),barrier=val(get(c,"barrier"));
   while(getline(cin,line)){
     auto req=parse(line);J* q=req.get();
     if(get(q,"close"))break;
     string code="("+reads+")("+dump(get(q,"keys"))+")";
     int ver=json_object_get_int(get(q,"version"));
     if(ver){
       engine.click();
       if(json_object_get_int(get(q,"probe")))cout<<engine.evaluate(code)<<endl;
       engine.evaluate("("+barrier+")("+to_string(ver)+")");
     }
     cout<<engine.evaluate(code)<<endl;
   }
   return 0;
 }catch(const exception& e){cerr<<e.what()<<endl;return 1;}
}
