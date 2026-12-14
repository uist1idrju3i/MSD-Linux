#ifndef MSD_FIREWALL_IPC_H
#define MSD_FIREWALL_IPC_H
#include <stdint.h>
#ifndef NETWORK_RUN
#define NETWORK_RUN "/run/msd-network"
#endif
#define FIREWALL_CONTROL NETWORK_RUN "/guard/control"
enum firewall_operation { CHECK_START = 1, CHECK_CONNECT, CHECK_RETRY, CHECK_ALLOWED, CHECK_DENIED,
                          POLICY_QUERY, WIRED_READY, WIFI_AVAILABLE };
struct firewall_request { uint32_t operation, ifindex; uint64_t generation; };
#endif
