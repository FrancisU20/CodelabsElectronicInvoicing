import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyStore;
import java.security.cert.X509Certificate;
import java.util.Arrays;
import java.util.Collections;
import java.util.Scanner;
import javax.xml.parsers.DocumentBuilderFactory;
import javax.xml.transform.TransformerFactory;
import javax.xml.transform.dom.DOMSource;
import javax.xml.transform.stream.StreamResult;
import org.w3c.dom.Document;
import xades4j.algorithms.EnvelopedSignatureTransform;
import xades4j.production.BasicSignatureOptions;
import xades4j.production.DataObjectReference;
import xades4j.production.SignatureAlgorithms;
import xades4j.production.SignedDataObjects;
import xades4j.production.XadesBesSigningProfile;
import xades4j.properties.DataObjectFormatProperty;
import xades4j.providers.impl.DirectKeyingDataProvider;

public final class InvoiceSigner {
    private static final String RSA_SHA1 = "http://www.w3.org/2000/09/xmldsig#rsa-sha1";
    private static final String SHA1 = "http://www.w3.org/2000/09/xmldsig#sha1";

    public static void main(String[] arguments) throws Exception {
        if (arguments.length != 3) {
            throw new IllegalArgumentException("Expected invoice, PKCS12 and output paths");
        }
        var document = readInvoice(Path.of(arguments[0]));
        var identity = readIdentity(Path.of(arguments[1]));
        sign(document, identity);
        try (var output = Files.newOutputStream(Path.of(arguments[2]))) {
            TransformerFactory.newDefaultInstance().newTransformer()
                .transform(new DOMSource(document), new StreamResult(output));
        }
    }

    private static Document readInvoice(Path invoice) throws Exception {
        var factory = DocumentBuilderFactory.newDefaultInstance();
        factory.setNamespaceAware(true);
        factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
        try (InputStream input = Files.newInputStream(invoice)) {
            return factory.newDocumentBuilder().parse(input);
        }
    }

    private static KeyStore.PrivateKeyEntry readIdentity(Path certificate) throws Exception {
        var password = new Scanner(System.in, StandardCharsets.UTF_8).nextLine().toCharArray();
        var protection = new KeyStore.PasswordProtection(password);
        try (InputStream input = Files.newInputStream(certificate)) {
            var identities = KeyStore.getInstance("PKCS12");
            identities.load(input, password);
            var aliases = Collections.list(identities.aliases());
            if (aliases.size() != 1 || !identities.isKeyEntry(aliases.getFirst())) {
                throw new IllegalArgumentException("Expected one signing key");
            }
            return (KeyStore.PrivateKeyEntry) identities.getEntry(aliases.getFirst(), protection);
        } finally {
            protection.destroy();
            Arrays.fill(password, '\0');
        }
    }

    private static void sign(Document document, KeyStore.PrivateKeyEntry identity) throws Exception {
        var root = document.getDocumentElement();
        root.setIdAttribute("id", true);
        var provider = new DirectKeyingDataProvider(
            (X509Certificate) identity.getCertificate(), identity.getPrivateKey());
        var algorithms = new SignatureAlgorithms()
            .withSignatureAlgorithm("RSA", RSA_SHA1)
            .withDigestAlgorithmForDataObjectReferences(SHA1)
            .withDigestAlgorithmForReferenceProperties(SHA1);
        var reference = new DataObjectReference("#" + root.getAttribute("id"))
            .withTransform(new EnvelopedSignatureTransform())
            .withDataObjectFormat(new DataObjectFormatProperty("text/xml"));
        new XadesBesSigningProfile(provider)
            .withBasicSignatureOptions(new BasicSignatureOptions().signKeyInfo(true))
            .withSignatureAlgorithms(algorithms)
            .newSigner().sign(new SignedDataObjects(reference), root);
    }
}
