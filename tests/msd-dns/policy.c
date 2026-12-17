#include <assert.h>
#include <stdio.h>
#include "../../package/msd-dns/policy.h"

int main(void)
{
	struct dns_policy p = {0};
	assert(dns_recheck_interval(DNS_OFF) == 10000);
	for (unsigned active = 0; active < DNS_OFF; active++) {
		assert(dns_recheck_interval(active) == 30000);
		assert(dns_recheck_deadline(active, 30000, 1000, 1) == 30000);
	}
	assert(dns_recheck_deadline(DNS_OFF, 11000, 1000, 0) == 11000);
	assert(dns_recheck_deadline(DNS_OFF, 11000, 1000, 1) == 3000);
	assert(dns_recheck_deadline(DNS_OFF, 11000, 1000, 100) == 3000);
	assert(dns_recheck_deadline(DNS_OFF, 13000, 3000, 1) == 5000);
	assert(dns_recheck_deadline(DNS_OFF, 4000, 3000, 1) == 4000);
	for (unsigned active = 0; active < DNS_OFF; active++)
		assert(dns_probe_deadline(active, 1000, 34000) == 6000);
	uint64_t recovery_at = 1000 + dns_recheck_interval(DNS_OFF);
	uint64_t wake = dns_probe_deadline(DNS_OFF, 1000, recovery_at);
	assert(wake == recovery_at);
	recovery_at = wake + 9000 + dns_recheck_interval(DNS_OFF);
	assert(dns_probe_deadline(DNS_OFF, wake, recovery_at) == recovery_at);
	assert(dns_probe_deadline(DNS_OFF, recovery_at, recovery_at) == recovery_at);
	assert(dns_combine(UNREACHABLE, UNREACHABLE) == UNREACHABLE);
	assert(dns_combine(UNREACHABLE, HEALTHY) == HEALTHY);
	assert(dns_combine(REFUSED, HEALTHY) == HEALTHY);
	assert(dns_combine(OTHER, REFUSED) == OTHER);
	assert(dns_combine(HEALTHY, CERTIFICATE) == CERTIFICATE);
	assert(dns_combine(CERTIFICATE, HEALTHY) == CERTIFICATE);
	assert(dns_combine(UNREACHABLE, REFUSED) == REFUSED);
	assert(dns_active_result(&p, UNREACHABLE, 1) == 0);
	assert(dns_active_result(&p, UNREACHABLE, 9999) == 0);
	assert(dns_active_result(&p, UNREACHABLE, 10001) == 1);
	dns_policy_switch(&p, 0);
	assert(dns_active_result(&p, CERTIFICATE, 1) == 1);
	dns_policy_switch(&p, 1);
	assert(dns_active_result(&p, REFUSED, 1) == 1);
	assert(dns_active_result(&p, REFUSED, 5001) == 2);
	dns_policy_switch(&p, 2);
	for (unsigned i = 1; i < 100; i++) {
		assert(dns_active_result(&p, UNREACHABLE, i * 5000) == 2);
		assert(dns_active_result(&p, OTHER, i * 5000 + 1) == 2);
		assert(dns_active_result(&p, REFUSED, i * 5000 + 2) == 2);
		assert(dns_active_result(&p, HEALTHY, i * 5000 + 3) == 2);
	}
	assert(dns_recovery_result(&p, 0, HEALTHY) == 2);
	assert(dns_recovery_result(&p, 0, HEALTHY) == 2);
	assert(dns_recovery_result(&p, 0, OTHER) == 2);
	assert(dns_recovery_result(&p, 0, HEALTHY) == 2);
	assert(dns_recovery_result(&p, 0, HEALTHY) == 2);
	assert(dns_recovery_result(&p, 0, HEALTHY) == 0);
	dns_policy_switch(&p, 1);
	assert(p.recovery[0] == 0 && p.refused == 0 && p.unreachable_since == 0);
	assert(dns_active_result(&p, REFUSED, 1) == 1);
	assert(dns_active_result(&p, OTHER, 5001) == 1);
	assert(dns_active_result(&p, REFUSED, 10001) == 1);
	dns_policy_switch(&p, 2);
	assert(dns_active_result(&p, CERTIFICATE, 1) == DNS_OFF);
	puts("DNS_POLICY unreachable=10s cert=immediate refused=2 other=no-switch recovery=3 reset=1 flapping=bounded");
	return 0;
}
