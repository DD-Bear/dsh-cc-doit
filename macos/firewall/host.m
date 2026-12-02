// SPDX-License-Identifier: MIT
#import <NetworkExtension/NetworkExtension.h>
#import <SystemExtensions/SystemExtensions.h>

static NSString *const provider = @"io.github.dd-bear.cc-doit.firewall.filter";
static NSString *action;
static void finish(NSError *error) {
    if (error) fprintf(stderr, "%s\n", error.localizedDescription.UTF8String);
    exit(error ? 2 : 0);
}
static void configure(void) {
    NEFilterManager *manager = NEFilterManager.sharedManager;
    [manager loadFromPreferencesWithCompletionHandler:^(NSError *error) {
        if (error) finish(error);
        BOOL ours = [manager.providerConfiguration.filterDataProviderBundleIdentifier isEqual:provider];
        if ([action isEqual:@"status"]) {
            puts(ours && manager.enabled ? "enabled" : "disabled");
            exit(0);
        }
        if ([action isEqual:@"rollback"]) {
            if (!ours) exit(0);
            [manager removeFromPreferencesWithCompletionHandler:^(NSError *e) { finish(e); }];
            return;
        }
        if (manager.providerConfiguration && !ours) {
            fputs("Another filter configuration is present\n", stderr);
            exit(2);
        }
        NEFilterProviderConfiguration *configuration = [NEFilterProviderConfiguration new];
        configuration.filterSockets = YES;
        configuration.filterDataProviderBundleIdentifier = provider;
        manager.providerConfiguration = configuration;
        manager.localizedDescription = @"CC_Doit Claude Desktop UDP";
        manager.enabled = YES;
        [manager saveToPreferencesWithCompletionHandler:^(NSError *e) { finish(e); }];
    }];
}
@interface Activation : NSObject <OSSystemExtensionRequestDelegate>
@end
@implementation Activation
- (void)request:(OSSystemExtensionRequest *)r didFinishWithResult:(OSSystemExtensionRequestResult)result {
    if (result != OSSystemExtensionRequestCompleted) { fputs("Restart required\n", stderr); exit(2); }
    configure();
}
- (void)request:(OSSystemExtensionRequest *)r didFailWithError:(NSError *)error { finish(error); }
- (void)requestNeedsUserApproval:(OSSystemExtensionRequest *)r { fputs("Approve the extension in System Settings\n", stderr); }
- (OSSystemExtensionReplacementAction)request:(OSSystemExtensionRequest *)r actionForReplacingExtension:(OSSystemExtensionProperties *)old withExtension:(OSSystemExtensionProperties *)new {
    return OSSystemExtensionReplacementActionReplace;
}
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 2) return 2;
        action = [NSString stringWithUTF8String:argv[1]];
        if ([action isEqual:@"apply"]) {
            static Activation *delegate;
            delegate = [Activation new];
            OSSystemExtensionRequest *request = [OSSystemExtensionRequest activationRequestForExtension:provider queue:dispatch_get_main_queue()];
            request.delegate = delegate;
            [OSSystemExtensionManager.sharedManager submitRequest:request];
        } else if ([action isEqual:@"rollback"] || [action isEqual:@"status"]) configure();
        else return 2;
        [[NSRunLoop mainRunLoop] run];
    }
}
