/**
 * The other end of Page.sys.mjs. A page's process can only take rights away from Claude here,
 * so a hacked one gains nothing.
 */
export class ZenBridgePageParent extends JSWindowActorParent {
  static onSecret = () => {};

  receiveMessage({ name }) {
    if (name === "sawSecret") {
      ZenBridgePageParent.onSecret(this.manager);
    }
  }
}
