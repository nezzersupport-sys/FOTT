# Android prototype status

- Android app uploads a resized JPEG image directly to Google Lens using its web upload endpoint.
- It requests the dedicated Google Lens Products view when the page exposes the Products tab (udm=37).
- It extracts candidate links from the returned HTML, keeps only AliExpress product-page URLs, verifies reachability, removes duplicates, and displays the links in the app.
- Product pages open inside the app using WebView.
- No paid API key is used.

## Limitations

Google Lens is a website interface, not a supported public API. Google may change the upload flow, page markup, redirects, or bot protections; automated results are not guaranteed. This APK build is for user-side live testing. A successful compile does not prove that Google Lens accepts the upload or returns AliExpress product links for every image.
