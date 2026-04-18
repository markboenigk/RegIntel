#!/bin/bash

# Script to test deployment package size with Delta Lake
# This helps assess if we can use ZIP deployment or need container images

set -e

echo "📦 Testing Deployment Package Size with Delta Lake"
echo "=================================================="
echo ""

LAMBDA_DIR="src/fda_warning_letters_info_to_silver"
PACKAGE_DIR="${LAMBDA_DIR}/package"
ZIP_FILE="${LAMBDA_DIR}/test-package.zip"

# Clean up any existing package
rm -rf "$PACKAGE_DIR" "$ZIP_FILE" 2>/dev/null || true

# Create package directory
mkdir -p "$PACKAGE_DIR"

echo "📋 Current requirements.txt:"
cat "${LAMBDA_DIR}/requirements.txt"
echo ""

echo "📥 Installing dependencies (including deltalake)..."
# Test with deltalake added
pip install python-dotenv deltalake -t "$PACKAGE_DIR/" --quiet

echo ""
echo "📊 Package size analysis:"
echo ""

# Get size of package directory (macOS compatible)
PACKAGE_SIZE=$(du -sh "$PACKAGE_DIR" | cut -f1)
PACKAGE_SIZE_KB=$(du -sk "$PACKAGE_DIR" | cut -f1)
PACKAGE_SIZE_MB=$(echo "scale=2; $PACKAGE_SIZE_KB / 1024" | bc)

echo "   Unzipped size: $PACKAGE_SIZE ($PACKAGE_SIZE_MB MB)"

# Create zip file
echo ""
echo "🗜️  Creating ZIP file..."
cd "$PACKAGE_DIR"
zip -r "../test-package.zip" . -q
cd - > /dev/null

# Get zip size (macOS compatible)
ZIP_SIZE=$(du -sh "$ZIP_FILE" | cut -f1)
ZIP_SIZE_KB=$(du -sk "$ZIP_FILE" | cut -f1)
ZIP_SIZE_MB=$(echo "scale=2; $ZIP_SIZE_KB / 1024" | bc)

echo "   Zipped size: $ZIP_SIZE ($ZIP_SIZE_MB MB)"
echo ""

# Check Lambda limits
ZIP_LIMIT_MB=50
UNZIPPED_LIMIT_MB=250

echo "📏 Lambda Deployment Limits:"
echo "   ZIP limit: ${ZIP_LIMIT_MB} MB"
echo "   Unzipped limit: ${UNZIPPED_LIMIT_MB} MB"
echo ""

# Compare
ZIP_OK=$(echo "$ZIP_SIZE_MB < $ZIP_LIMIT_MB" | bc)
UNZIPPED_OK=$(echo "$PACKAGE_SIZE_MB < $UNZIPPED_LIMIT_MB" | bc)

if [ "$ZIP_OK" -eq 1 ] && [ "$UNZIPPED_OK" -eq 1 ]; then
    echo "✅ Package fits within Lambda ZIP limits!"
    echo "   Can use ZIP deployment"
elif [ "$UNZIPPED_OK" -eq 1 ]; then
    echo "⚠️  ZIP exceeds ${ZIP_LIMIT_MB} MB limit, but unzipped is OK"
    echo "   Recommendation: Use Lambda Layer for deltalake"
else
    echo "❌ Package exceeds Lambda limits"
    echo "   Recommendation: Use Container Image deployment"
fi

echo ""
echo "📦 Top 10 largest packages:"
du -sh "$PACKAGE_DIR"/* 2>/dev/null | sort -hr | head -10

echo ""
echo "🧹 Cleaning up test package..."
rm -rf "$PACKAGE_DIR" "$ZIP_FILE"

echo ""
echo "✅ Size assessment complete!"
