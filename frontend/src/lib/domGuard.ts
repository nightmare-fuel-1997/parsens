// Defensive guard against third-party browser extensions / built-in translators that wrap
// or detach text nodes inside React-managed DOM subtrees (causing NotFoundError on
// insertBefore / removeChild during loading toggles or route transitions).

export interface MutableNodeLike {
  removeChild: <T extends Node>(child: T) => T;
  insertBefore: <T extends Node>(node: T, child: Node | null) => T;
}

let guardInstalled = false;

export function installDomMutationGuard(targetNodeProto?: MutableNodeLike): void {
  const proto =
    targetNodeProto ??
    (typeof Node !== 'undefined' && Node.prototype ? (Node.prototype as MutableNodeLike) : undefined);
  if (!proto) return;
  if (!targetNodeProto) {
    if (guardInstalled) return;
    guardInstalled = true;
  }

  const origRemoveChild = proto.removeChild;
  const origInsertBefore = proto.insertBefore;

  proto.removeChild = function patchedRemoveChild<T extends Node>(this: Node, child: T): T {
    if (child && child.parentNode !== this) {
      if (typeof console !== 'undefined' && console.warn) {
        console.warn('DOM guard: skipped detached removeChild node');
      }
      return child;
    }
    return origRemoveChild.call(this, child) as T;
  };

  proto.insertBefore = function patchedInsertBefore<T extends Node>(
    this: Node,
    newNode: T,
    referenceNode: Node | null,
  ): T {
    if (referenceNode && referenceNode.parentNode !== this) {
      if (typeof console !== 'undefined' && console.warn) {
        console.warn('DOM guard: recovered detached insertBefore via appendChild');
      }
      return this.appendChild(newNode);
    }
    return origInsertBefore.call(this, newNode, referenceNode) as T;
  };
}
