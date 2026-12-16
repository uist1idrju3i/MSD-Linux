#include <linux/nl80211.h>
#include <net/if.h>
#include <netlink/genl/ctrl.h>
#include <netlink/genl/genl.h>
#include <netlink/msg.h>
#include <stdio.h>

static int state(struct nl_msg *message, void *argument)
{
    struct nlattr *attrs[NL80211_ATTR_MAX + 1];
    struct nlmsghdr *header = nlmsg_hdr(message);
    (void)argument;
    if (genlmsg_parse(header, 0, attrs, NL80211_ATTR_MAX, NULL) || !attrs[NL80211_ATTR_PS_STATE]) return NL_SKIP;
    printf("DUAL_PS state=%u\n", nla_get_u32(attrs[NL80211_ATTR_PS_STATE]));
    return NL_OK;
}

int main(void)
{
    struct nl_sock *sock = nl_socket_alloc();
    struct nl_msg *message = nlmsg_alloc();
    if (!sock || !message || genl_connect(sock)) return 1;
    int family = genl_ctrl_resolve(sock, "nl80211");
    unsigned int index = if_nametoindex("wlan0");
    if (family < 0 || !index || !genlmsg_put(message, 0, 0, family, 0, 0, NL80211_CMD_GET_POWER_SAVE, 0) ||
        nla_put_u32(message, NL80211_ATTR_IFINDEX, index) ||
        nl_socket_modify_cb(sock, NL_CB_VALID, NL_CB_CUSTOM, state, NULL) || nl_send_auto(sock, message) < 0) return 1;
    int result = nl_recvmsgs_default(sock);
    if (result < 0) printf("DUAL_PS error=%d\n", result);
    nlmsg_free(message); nl_socket_free(sock);
    return result < 0;
}
