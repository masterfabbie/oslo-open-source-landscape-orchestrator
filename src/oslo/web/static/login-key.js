// Second step of the sign-in: asks the browser for the security key and sends its answer.
// The options come from the page (#key-options); binary values are base64url.
(function () {
  "use strict";

  var source = document.getElementById("key-options");
  if (!source) return;
  var data = JSON.parse(source.textContent);
  var form = document.getElementById("key-form");
  var button = document.getElementById("key-button");
  var message = document.getElementById("key-message");
  var label = button.textContent;

  function decode(text) {
    var plain = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(plain, function (c) {
      return c.charCodeAt(0);
    });
  }

  function encode(buffer) {
    var plain = String.fromCharCode.apply(null, new Uint8Array(buffer));
    return btoa(plain).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function show(text) {
    message.textContent = text;
    message.hidden = false;
  }

  function ask() {
    message.hidden = true;
    if (!window.PublicKeyCredential) {
      show(data.unsupported);
      return;
    }
    button.disabled = true;
    button.textContent = data.waiting;
    var options = Object.assign({}, data.options, {
      challenge: decode(data.options.challenge),
      allowCredentials: data.options.allowCredentials.map(function (key) {
        return Object.assign({}, key, { id: decode(key.id) });
      }),
    });
    navigator.credentials.get({ publicKey: options }).then(
      function (credential) {
        form.elements.credential.value = JSON.stringify({
          id: encode(credential.rawId),
          rawId: encode(credential.rawId),
          type: credential.type,
          response: {
            clientDataJSON: encode(credential.response.clientDataJSON),
            authenticatorData: encode(credential.response.authenticatorData),
            signature: encode(credential.response.signature),
          },
        });
        form.submit();
      },
      function (error) {
        button.disabled = false;
        button.textContent = label;
        // Certificate errors and the like are a matter of the address, not of the key.
        show(error.name === "SecurityError" ? data.unsupported : data.cancelled);
      },
    );
  }

  button.addEventListener("click", ask);
  if (data.start) ask();
})();
