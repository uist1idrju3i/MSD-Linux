#ifndef MSD_DNS_POLICY_H
#define MSD_DNS_POLICY_H

#include <stdint.h>

enum probe_result { UNREACHABLE, HEALTHY, CERTIFICATE, REFUSED, OTHER };
enum { PROFILE_COUNT = 3, DNS_OFF = 3 };

static uint64_t dns_recheck_interval(unsigned active)
{
	return active == DNS_OFF ? 10000 : 30000;
}

static uint64_t dns_recheck_deadline(unsigned active, uint64_t periodic, uint64_t last, int pending)
{
	uint64_t event = last + 2000;
	return active == DNS_OFF && pending && event < periodic ? event : periodic;
}

struct dns_policy {
	unsigned active;
	unsigned refused;
	unsigned recovery[PROFILE_COUNT];
	uint64_t unreachable_since;
};

static uint64_t dns_probe_deadline(unsigned active, uint64_t begin, uint64_t recovery_at)
{
	return active == DNS_OFF ? recovery_at : begin + 5000;
}

static enum probe_result dns_combine(enum probe_result a, enum probe_result b)
{
	if (a == CERTIFICATE || b == CERTIFICATE)
		return CERTIFICATE;
	if (a == HEALTHY || b == HEALTHY)
		return HEALTHY;
	if (a == OTHER || b == OTHER)
		return OTHER;
	return a == REFUSED || b == REFUSED ? REFUSED : UNREACHABLE;
}

static unsigned dns_active_result(struct dns_policy *p, enum probe_result result, uint64_t now)
{
	if (result == UNREACHABLE) {
		if (!p->unreachable_since)
			p->unreachable_since = now;
	} else {
		p->unreachable_since = 0;
	}
	p->refused = result == REFUSED ? p->refused + 1 : 0;
	if (result == CERTIFICATE || p->refused >= 2 ||
	    (p->unreachable_since && now - p->unreachable_since >= 10000))
		return p->active + 1;
	return p->active;
}

static unsigned dns_recovery_result(struct dns_policy *p, unsigned profile, enum probe_result result)
{
	if (result != HEALTHY)
		p->recovery[profile] = 0;
	else if (p->recovery[profile] < 3)
		p->recovery[profile]++;
	return p->recovery[profile] >= 3 ? profile : p->active;
}

static void dns_policy_switch(struct dns_policy *p, unsigned profile)
{
	*p = (struct dns_policy){.active = profile};
}
#endif
