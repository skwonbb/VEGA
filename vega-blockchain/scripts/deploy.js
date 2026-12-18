const hre = require("hardhat");

async function main() {
    const [deployer] = await hre.ethers.getSigners();
    console.log("Deploying with:", deployer.address);

    const balance = await hre.ethers.provider.getBalance(deployer.address);
    console.log("Balance:", hre.ethers.formatEther(balance), "ETH");

    console.log("\n[1/2] Deploying Groth16Verifier...");
    const Verifier = await hre.ethers.getContractFactory("Groth16Verifier");
    const verifier = await Verifier.deploy();
    await verifier.waitForDeployment();
    const verifierAddr = await verifier.getAddress();
    console.log("Groth16Verifier deployed:", verifierAddr);

    console.log("\n[2/2] Deploying VEGAAudit...");
    const VEGAAudit = await hre.ethers.getContractFactory("VEGAAudit");
    const vegaAudit = await VEGAAudit.deploy(verifierAddr);
    await vegaAudit.waitForDeployment();
    const auditAddr = await vegaAudit.getAddress();
    console.log("VEGAAudit deployed:", auditAddr);

    const balanceAfter = await hre.ethers.provider.getBalance(deployer.address);
    const cost = balance - balanceAfter;
    console.log("\n=== Deployment Summary ===");
    console.log("Groth16Verifier:", verifierAddr);
    console.log("VEGAAudit:", auditAddr);
    console.log("Deployment cost:", hre.ethers.formatEther(cost), "ETH");
    console.log("Remaining balance:", hre.ethers.formatEther(balanceAfter), "ETH");
}

main().catch((error) => {
    console.error(error);
    process.exitCode = 1;
});
