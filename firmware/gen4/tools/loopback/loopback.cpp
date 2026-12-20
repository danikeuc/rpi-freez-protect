// Linux workstation integration probe. Destination is always the local loopback socket.
// Input over stdin is a new, test-only token. Nothing from a device or settings file.
#include "observation.h"
#include "hub_exchange.h"
#include "managed_display.h"
#include "http_exchange.h"
#include <arpa/inet.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <string>

struct Local {
  int fd = -1;
  int port = 0;
  bool connect(uint32_t) {
    fd = ::socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return false;
    timeval timeout{1, 0};
    if (::setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) ||
        ::setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout))) return false;
    sockaddr_in peer{};
    peer.sin_family = AF_INET;
    peer.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    peer.sin_port = htons(uint16_t(port));
    return ::connect(fd, reinterpret_cast<sockaddr*>(&peer), sizeof(peer)) == 0;
  }
  int send(const char* data, size_t count) {
    int n = int(::send(fd, data, count, MSG_NOSIGNAL));
    return n > 0 ? n : -2;
  }
  int read() {
    unsigned char b;
    return ::recv(fd, &b, 1, 0) == 1 ? int(b) : -2;
  }
  uint32_t now() const {
    using namespace std::chrono;
    return uint32_t(duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count());
  }
  void idle() const { usleep(1000); }
  void stop() { if (fd>=0) ::close(fd); fd=-1; }
};

// No external destination is reachable. The Manager and clock are test adapters.
// The managed binding uses a synthetic private host, mapped to Local above.
struct ManagedLocal : gen4::ManagedIo {
  Local& socket;
  uint64_t id;
  int profiles=0, calls=0, reports=0;
  bool bad=false;
  ManagedLocal(Local& local, const char* seed):socket(local),id(std::strtoull(seed,nullptr,16)) {}
  uint32_t now() const override { return 200; }
  bool live() const override { return true; }
  uint32_t random_word() override {
    auto part=uint32_t(id>>32); id <<= 32; return part;
  }
  bool exchange(bool tls,const char* host,uint16_t port,const char* req,
                char* body,size_t cap,size_t& len,bool obs) override {
    const std::string line(req);
    if(!tls && obs && std::string(host)=="10.0.0.2" &&
         port==socket.port && line.find("GET /api/v1/display/observation HTTP/1.0\r\n")==0){
      ++calls;
      uint32_t start=0;
      return gen4::http_exchange(socket,req,body,cap,len,start,true);
    }
    const char* reply=nullptr;
    if(tls && !obs && std::string(host)=="10.0.0.1" && port==8443){
      if(line.find("GET /v1/devices/self/profile HTTP/1.0\r\n")==0){
        ++profiles;
        reply=R"({"schema_version":1,"revision":7,"lease_seconds":120,"room":"Fixture","features":["freeze"],"action_features":[],"roon_zone_id":null,"blocked":{}})";
      }else if(line.find("POST /v1/devices/self/capabilities HTTP/1.0\r\n")==0 &&
               line.find("\"feature\":\"freeze\"")!=std::string::npos){
        ++reports;
        reply="{}";
      }
    }
    if(!reply || std::strlen(reply)>=cap){bad=true;return false;}
    len=std::strlen(reply);std::memcpy(body,reply,len+1);return true;
  }
};

int main(int argc, char** argv) {
  if(argc!=4) return 2;
  Local io; io.port=std::atoi(argv[1]);
  if(io.port<1024 || io.port>65535) return 3;
  std::string token;
  if(!std::getline(std::cin,token)) return 4;
  char req[896]{}, body[4097]{};
  const std::string authority="127.0.0.1:"+std::to_string(io.port);
  if(!gen4::build_observation_request(authority.c_str(), token.c_str(), argv[2],req,sizeof(req))) return 5;
  if(std::string(req).find("GET /api/v1/display/observation HTTP/1.0\r\n")!=0 ||
     std::strstr(req,"X-Display-Token") || std::strstr(req,"Authorization:")) return 6;
  size_t len=0;uint32_t started=0;
  if(std::string(argv[3])=="managed"){
    gen4::Connectivity b{};
    std::strcpy(b.manager.url,"https://10.0.0.1:8443");
    std::strcpy(b.manager.ca_pem,"-----BEGIN CERTIFICATE-----\nfixture\n-----END CERTIFICATE-----");
    std::strcpy(b.manager.credential,"synthetic-manager");
    std::snprintf(b.pi_status.url,sizeof(b.pi_status.url),"http://10.0.0.2:%d",io.port);
    std::strcpy(b.pi_status.token,token.c_str());
    ManagedLocal test(io,argv[2]);
    gen4::ManagedDisplay display;
    display.poll(b,1,0,test);
    const auto& view=display.snapshot();
    if(test.bad || test.calls!=1 || test.profiles!=1 || test.reports!=int(view.freeze_valid)) return 11;
    if(!view.freeze_valid){ std::cout << "unavailable" << std::endl; return 0; }
    const auto& v=view.freeze;
    if(v.may_start || !gen4::observation_fresh(v,view.freeze_ms,test.now()) ||
        gen4::observation_fresh(v,view.freeze_ms,view.freeze_ms+v.valid_for_ms)) return 12;
    std::cout << (v.command==gen4::Command::Drain?"DRAIN":v.command==gen4::Command::Supply?"SUPPLY":"?")
              << " " << v.remaining_seconds << " " << v.decision_age_ms << " " << v.valid_for_ms << std::endl;
    return 0;
  }
  if(!gen4::hub_exchange(io,gen4::Action::None,authority.c_str(),token.c_str(),body,sizeof(body),len,started,argv[2])){
    std::cout << "unavailable" << std::endl;
    return 0;
  }
  gen4::Status val{}, old{};
  std::string wrong=argv[2]; wrong[0]=wrong[0]=='0'?'1':'0';
  if(gen4::parse_observation(body,len,wrong.c_str(),old)) return 7;
  if(!gen4::parse_observation(body,len,argv[2],val) || val.may_start) return 8;
  const uint32_t ttl=val.valid_for_ms;
  if(ttl<1 || ttl>5000 || val.decision_age_ms+ttl>45000) return 9;
  for(uint32_t begin:{started, 0xfffffff0u}){
     if(!gen4::observation_fresh(val, begin, begin+ttl-1) ||
         gen4::observation_fresh(val, begin, begin+ttl) ||
         gen4::observation_fresh(val, begin, begin+ttl+50)) return 10;
  }
  std::cout << (val.command==gen4::Command::Drain?"DRAIN":val.command==gen4::Command::Supply?"SUPPLY":"?")
            << " " << val.remaining_seconds << " " << val.decision_age_ms << " " << ttl << std::endl;
}
