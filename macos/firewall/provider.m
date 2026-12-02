// SPDX-License-Identifier: MIT
#import <NetworkExtension/NetworkExtension.h>
#import <Security/Security.h>
#import <netinet/in.h>
#import <os/log.h>

@interface ClaudeUDPFilter : NEFilterDataProvider
@end

static SecRequirementRef requirement;
static os_log_t verdictLog;

@implementation ClaudeUDPFilter
- (void)startFilterWithCompletionHandler:(void (^)(NSError *))completion {
    static dispatch_once_t once;
    static OSStatus status;
    dispatch_once(&once, ^{
        verdictLog = os_log_create("io.github.dd-bear.cc-doit.firewall.filter", "verdict");
        status = SecRequirementCreateWithString(CFSTR("anchor apple generic and certificate leaf[subject.OU] = Q6L2SF6YDW and (identifier \"com.anthropic.claudefordesktop\" or identifier \"com.anthropic.claudefordesktop.helper\")"), 0, &requirement);
    });
    completion(status == errSecSuccess ? nil : [NSError errorWithDomain:NSOSStatusErrorDomain code:status userInfo:nil]);
}

- (NEFilterNewFlowVerdict *)handleNewFlow:(NEFilterFlow *)flow {
    if (![flow isKindOfClass:NEFilterSocketFlow.class] ||
        flow.direction != NETrafficDirectionOutbound ||
        ((NEFilterSocketFlow *)flow).socketProtocol != IPPROTO_UDP ||
        !flow.sourceAppAuditToken) return NEFilterNewFlowVerdict.allowVerdict;
    NSDictionary *attributes = @{(__bridge NSString *)kSecGuestAttributeAudit: flow.sourceAppAuditToken};
    SecCodeRef code = NULL;
    if (SecCodeCopyGuestWithAttributes(NULL, (__bridge CFDictionaryRef)attributes, 0, &code))
        return NEFilterNewFlowVerdict.allowVerdict;
    BOOL matches = requirement && SecCodeCheckValidity(code, 0, requirement) == errSecSuccess;
    CFRelease(code);
    if (!matches) return NEFilterNewFlowVerdict.allowVerdict;
    os_log(verdictLog, "Dropped outbound UDP flow from a verified Claude Desktop process");
    return NEFilterNewFlowVerdict.dropVerdict;
}
@end

int main(void) {
    @autoreleasepool {
        [NEProvider startSystemExtensionMode];
        dispatch_main();
    }
}
