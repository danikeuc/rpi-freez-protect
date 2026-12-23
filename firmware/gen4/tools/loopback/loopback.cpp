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

// This historical parser-only probe substitutes a local socket for the Hub TLS
// adapter. The independent TLS probe exercises the real adapter.
#include "managed_local.h"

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
    std::snprintf(b.pi_status.url,sizeof(b.pi_status.url),"https://10.0.0.2:%d",io.port);
    std::strcpy(b.pi_status.token,token.c_str());
    ManagedLocal<Local> test(io, io.port, argv[2]);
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
