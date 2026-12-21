#pragma once

#include <ctime>
#include <memory>
#include <new>
#include <mbedtls/ctr_drbg.h>
#include <mbedtls/entropy.h>
#include <mbedtls/ssl.h>
#include <mbedtls/x509_crt.h>
#include "hub_endpoint.h"
#include "model.h"

namespace gen4 {
// One authenticated TLS session per observation. Both the ESP32 and the Linux
// probe supply nonblocking TCP only. No raw send is exposed to the HTTP caller.
template<class Wire>
class HubTls {
 public:
  HubTls(Wire& wire, const char* host, const char* ca)
      : wire_(wire), host_(host), ca_(ca) {}

  bool connect(uint32_t timeout) {
    const uint32_t start = now();
    if (!valid() || !private_address(host_, ip_) || !ca_ || !*ca_) return false;
    state_.reset(new (std::nothrow) State);
    if (!state_) return false;
    State& s = *state_;
    if (mbedtls_x509_crt_parse(&s.roots, reinterpret_cast<const unsigned char*>(ca_),
                               std::strlen(ca_) + 1) != 0 ||
        mbedtls_ctr_drbg_seed(&s.random, mbedtls_entropy_func, &s.entropy, nullptr, 0) != 0 ||
        mbedtls_ssl_config_defaults(&s.conf, MBEDTLS_SSL_IS_CLIENT, MBEDTLS_SSL_TRANSPORT_STREAM,
                                    MBEDTLS_SSL_PRESET_DEFAULT) != 0) return false;
    mbedtls_ssl_conf_authmode(&s.conf, MBEDTLS_SSL_VERIFY_REQUIRED);
    mbedtls_ssl_conf_ca_chain(&s.conf, &s.roots, nullptr);
    mbedtls_ssl_conf_rng(&s.conf, mbedtls_ctr_drbg_random, &s.random);
    mbedtls_ssl_conf_verify(&s.conf, verify, this);
    if (mbedtls_ssl_setup(&s.ssl, &s.conf) != 0 ||
        mbedtls_ssl_set_hostname(&s.ssl, host_) != 0) return false;
    mbedtls_ssl_set_bio(&s.ssl, &wire_, transmit, receive, nullptr);
    const uint32_t elapsed = now() - start;
    if (elapsed >= timeout || !valid() || !wire_.connect(timeout - elapsed)) return false;
    while (valid() && uint32_t(now() - start) < timeout) {
      const int rc = mbedtls_ssl_handshake(&s.ssl);
      if (rc == 0) {
        verified_ = s.leaf && mbedtls_ssl_get_verify_result(&s.ssl) == 0 &&
                    valid() && uint32_t(now() - start) < timeout;
        return verified_;
      }
      if (!pending(rc)) return false;
      idle();
    }
    return false;
  }

  int send(const char* data, size_t count) {
    if (!verified_ || !valid()) return -2;
    const int n = mbedtls_ssl_write(&state_->ssl,
                                    reinterpret_cast<const unsigned char*>(data), count);
    return n > 0 ? n : pending(n) ? -1 : -2;
  }
  int read() {
    if (!verified_ || !valid()) return -2;
    unsigned char byte;
    const int n = mbedtls_ssl_read(&state_->ssl, &byte, 1);
    return n == 1 ? int(byte) : pending(n) ? -1 : -2;
  }
  bool valid() const { return wire_.valid(); }
  uint32_t now() { return wire_.now(); }
  void idle() { wire_.idle(); }
  void stop() { verified_ = false; state_.reset(); wire_.stop(); }

 private:
  // Keep the TLS contexts off the FreeRTOS task stack.
  struct State {
    mbedtls_ssl_context ssl;
    mbedtls_ssl_config conf;
    mbedtls_x509_crt roots;
    mbedtls_ctr_drbg_context random;
    mbedtls_entropy_context entropy;
    bool leaf = false;
    State() {
      mbedtls_ssl_init(&ssl);
      mbedtls_ssl_config_init(&conf);
      mbedtls_x509_crt_init(&roots);
      mbedtls_ctr_drbg_init(&random);
      mbedtls_entropy_init(&entropy);
    }
    ~State() {
      mbedtls_ssl_free(&ssl);
      mbedtls_ssl_config_free(&conf);
      mbedtls_x509_crt_free(&roots);
      mbedtls_ctr_drbg_free(&random);
      mbedtls_entropy_free(&entropy);
    }
  };
  Wire& wire_;
  const char* host_;
  const char* ca_;
  unsigned char ip_[4]{};
  bool verified_ = false;
  std::unique_ptr<State> state_;

  static bool pending(int rc) {
    return rc == MBEDTLS_ERR_SSL_WANT_READ || rc == MBEDTLS_ERR_SSL_WANT_WRITE;
  }
  static int transmit(void* ctx, const unsigned char* data, size_t size) {
    Wire& wire = *static_cast<Wire*>(ctx);
    if (!wire.valid()) return MBEDTLS_ERR_SSL_INTERNAL_ERROR;
    const int n = wire.write(data, size);
    return n > 0 ? n : n == -1 ? MBEDTLS_ERR_SSL_WANT_WRITE : MBEDTLS_ERR_SSL_INTERNAL_ERROR;
  }
  static int receive(void* ctx, unsigned char* data, size_t size) {
    Wire& wire = *static_cast<Wire*>(ctx);
    if (!wire.valid()) return MBEDTLS_ERR_SSL_INTERNAL_ERROR;
    const int n = wire.receive(data, size);
    return n >= 0 ? n : n == -1 ? MBEDTLS_ERR_SSL_WANT_READ : MBEDTLS_ERR_SSL_INTERNAL_ERROR;
  }
  static bool calendar(time_t utc, mbedtls_x509_time& out) {
    struct tm t{};
    if (!gmtime_r(&utc, &t)) return false;
    out = {t.tm_year + 1900, t.tm_mon + 1, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec};
    return true;
  }
  static int verify(void* ctx, mbedtls_x509_crt* cert, int depth, uint32_t* flags) {
    HubTls& self = *static_cast<HubTls*>(ctx);
    // ESP-IDF can omit MBEDTLS_HAVE_TIME_DATE. Enforce dates at every depth
    // including the trust anchor, without ever clearing a library failure.
    const time_t utc = self.wire_.utc();
    mbedtls_x509_time start{}, end{};
    if (!self.valid() || !calendar(utc, start) || !calendar(utc + kStaleMs / 1000 + 1, end))
      return MBEDTLS_ERR_X509_FATAL_ERROR;
    if (mbedtls_x509_time_cmp(&cert->valid_from, &start) > 0)
      *flags |= MBEDTLS_X509_BADCERT_FUTURE;
    if (mbedtls_x509_time_cmp(&cert->valid_to, &end) <= 0)
      *flags |= MBEDTLS_X509_BADCERT_EXPIRED;
    if (depth == 0) {
      // A matching CN or a numeric DNS name alone is insufficient.
      for (auto san = &cert->subject_alt_names; san; san = san->next) {
        if (san->buf.tag == (MBEDTLS_ASN1_CONTEXT_SPECIFIC | MBEDTLS_X509_SAN_IP_ADDRESS) &&
            san->buf.len == sizeof(self.ip_) &&
            std::memcmp(san->buf.p, self.ip_, sizeof(self.ip_)) == 0)
          self.state_->leaf = true;
      }
      if (!self.state_->leaf) *flags |= MBEDTLS_X509_BADCERT_CN_MISMATCH;
    }
    return 0;
  }
};
}  // namespace gen4
